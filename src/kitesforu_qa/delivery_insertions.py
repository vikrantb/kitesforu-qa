"""Counts the insertions a speech recognizer hears that are the stammers and directed laughs or sighs the producer adds.

The producer voices a line with delivery its stored script does not carry. Until its stammer injector was retired
(``kitesforu-workers`` ``common/disfluency_injector``, since deleted) a line on the streaming path could be sent with a
stammer on its opening word ("It's— it's not ..."), and the voice director adds performed tags (``[laugh]``,
``[sigh]``) that a recognizer writes as "heh" or "ah". The pronunciation check scores its transcript against the
script, so each is an insertion, though no word was invented. Only what the producer injects is given back:

* a stammer: a turn's OPENING word, heard twice in a row, on a turn the injector may touch (not the Narrator's, six
  or more words, in a genre it stammered in when the record names one), on a job the audio worker completed while it
  still ran the injector. One per run, so a voice that loops the word still counts the other repeats; a doubled word
  anywhere else, or one the script does not have there, still counts;
* a laugh or sigh: a token a recognizer writes for one ("heh" for a laugh, "huh" or "hmm" for a sigh), once per run.
  Hesitations ("um", "uh") are not given back: the producer never injects them.

A spelled-out word ("M-A-R-A" for "Mara.") is neither: those letters are a defect a listener hears, and still count.
Tokens are normalised and aligned as ``number_spelling`` does, and no stretch gives back more than it inserted.
"""
from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Iterable, Optional

from kitesforu_qa.number_spelling import normalised_words

#: What a recognizer writes for a directed laugh or sigh. "huh", "hmm" and "mm" are how it writes a [sigh] the voice
#: director placed mid-sentence, so they stay beside the laughs.
LAUGHS_AND_SIGHS = frozenset("heh hehe ha hah haha hahaha ah ahh aah huh hmm mm mmm".split())

#: The genres the producer's injector stammered in, as it last ran (``disfluency_injector._FICTION_GENRES``): only its
#: fiction path (``_apply_fiction_disfluency``) doubled an opening word. Comedy and standup were injected into, but
#: through the non-fiction path, which never did. A record that names another genre gets no stammer given back.
STAMMER_GENRES = frozenset({
    "horror", "psychological_horror", "drama", "mystery", "romance", "thriller", "fiction", "storytelling", "story",
    "scifi", "sci-fi", "fantasy", "bedtime", "true_crime", "true-crime", "supernatural",
})

#: The injector left a line alone below this many words.
STAMMER_MIN_WORDS = 6

#: From this moment the audio worker served a build with no injector, so a job it completed from then on had no stammer
#: injected, and a doubled opening word on it counts. The producer can still direct one: IN-VEX
#: (``voice/in_vex_classifier``) may tag a line ``[stammers]`` for an ElevenLabs v3 voice, but only the copy sent to
#: the voice carries the tag, and the job records how many tags IN-VEX placed, not which action or where, so the
#: record cannot tell that stammer from one the voice made up.
STAMMER_INJECTOR_RETIRED_AT = datetime(2026, 12, 15, 6, 18, tzinfo=timezone.utc)


def stammers_were_injected(completed_at: Any) -> bool:
    """Whether the audio worker that completed the job still ran the stammer injector, from the job's ``completed_at``
    (a datetime, or an ISO-8601 string). True when the record does not say: a job with no readable completion time is
    judged as the injector may have voiced it, as a record with no genre is."""
    when = completed_at
    if isinstance(when, str):
        try:
            when = datetime.fromisoformat(when.strip().replace("Z", "+00:00"))
        except ValueError:
            return True
    if not isinstance(when, datetime):
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when < STAMMER_INJECTOR_RETIRED_AT


def delivery_insertions(turns: Iterable[tuple[str, str]], heard: str, genre: Optional[str] = None,
                        stammers_injected: bool = True) -> int:
    """The insertions in ``heard`` against the turns' text that are an injected stammer or a directed laugh or sigh.
    ``turns`` are ``(speaker, text)``; ``genre`` is the job's, or None when the record names none;
    ``stammers_injected`` is False for a job voiced after the injector was retired (:func:`stammers_were_injected`),
    which gets only its laughs and sighs back."""
    ref: list[str] = []
    openings: set[int] = set()
    for speaker, text in turns:
        words = normalised_words(text)
        if words and stammers_injected and _may_stammer(speaker, text, genre):
            openings.add(len(ref))
        ref.extend(words)
    hyp = normalised_words(heard)
    stammer_run = _runs(hyp, lambda a, b: a == b, min_length=2)
    laugh_run = _runs(hyp, lambda a, b: a in LAUGHS_AND_SIGHS and b in LAUGHS_AND_SIGHS, min_length=1,
                      member=LAUGHS_AND_SIGHS)
    given_back = 0
    counted: set[tuple[str, int]] = set()
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ref, hyp, autojunk=False).get_opcodes():
        inserted = (j2 - j1) - (i2 - i1)
        if tag not in ("insert", "replace") or inserted <= 0:
            continue
        openings_here = {_without_apostrophes(ref[k]) for k in openings if i1 - 1 <= k <= i2 and k < len(ref)}
        delivery = 0
        for j in range(j1, j2):
            if j in stammer_run and _without_apostrophes(hyp[j]) in openings_here:
                key = ("stammer", stammer_run[j])
            elif j in laugh_run:
                key = ("laugh", laugh_run[j])
            else:
                continue
            if key not in counted:
                counted.add(key)
                delivery += 1
        given_back += min(delivery, inserted)
    return given_back


def _may_stammer(speaker: str, text: str, genre: Optional[str]) -> bool:
    """Whether the injector may stammer this turn, as far as the record tells."""
    if (speaker or "").strip() == "Narrator" or len(text.split()) < STAMMER_MIN_WORDS:
        return False
    return genre is None or genre.strip().lower() in STAMMER_GENRES


def _without_apostrophes(word: str) -> str:
    """A script's curly "It’s" is "its" once normalised, and a recognizer writes "it's": the same word."""
    return word.replace("'", "")


def _runs(words: list[str], same_run, min_length: int, member: Optional[frozenset] = None) -> dict[int, int]:
    """Each position in a run of at least ``min_length`` words, mapped to the run's first position. Neighbours share a
    run when ``same_run(previous, word)``; with ``member``, only those words form runs."""
    runs: dict[int, int] = {}
    start = 0
    for j in range(1, len(words) + 1):
        if j < len(words) and same_run(words[j - 1], words[j]):
            continue
        if j - start >= min_length and (member is None or words[start] in member):
            runs.update({k: start for k in range(start, j)})
        start = j
    return runs
