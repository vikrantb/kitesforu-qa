"""Counts the insertions a speech recognizer hears that are the producer's own delivery, not words its script lacks.

The producer voices a line with delivery its stored script does not carry. On the streaming path a fiction line can be
sent with an injected stammer on its opening word ("It's— it's not ..."; ``kitesforu-workers``
``common/disfluency_injector.inject_disfluency_single_line``, called by ``stages/audio/tts_dispatcher``), and the
voice director adds performed tags (``[laugh]``, ``[sigh]``) that a recognizer writes as "heh" or "ah". The
pronunciation check scores its transcript against the script, so each of those is an insertion, though no word was
invented. Two shapes are given back here, and nothing else:

* a stammer: a word of the script, heard twice in a row where the script has it once. The word must be the script's
  at that place (in the differing stretch or beside it), so "twenty twenty" in a year nobody wrote still counts. One
  per run, so a voice that loops a word four times still counts the other repeats;
* a vocalisation: a non-lexical token a recognizer writes for a laugh, sigh, breath or hesitation.

A spelled-out word ("M-A-R-A" for "Mara.") is neither: those letters are a defect a listener hears, and still count.
Tokens are normalised and aligned as ``number_spelling`` does, the producer's own way, and no stretch gives back more
than it inserted.
"""
from __future__ import annotations

from difflib import SequenceMatcher

from kitesforu_qa.number_spelling import normalised_words

#: What a recognizer writes for a laugh, a sigh, a breath or a hesitation. "oh" is left out: scripts write it as a word.
VOCALISATIONS = frozenset(
    "heh hah ha haha hahaha ah ahh aah uh uhh um umm hmm hm mm mmm mhm er erm huh".split())


def delivery_insertions(reference: str, heard: str) -> int:
    """The insertions in ``heard`` against ``reference`` that are a stammer or a vocalisation."""
    ref, hyp = normalised_words(reference), normalised_words(heard)
    stammer_run = _stammer_runs(hyp)
    given_back = 0
    counted_runs: set[int] = set()
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ref, hyp, autojunk=False).get_opcodes():
        inserted = (j2 - j1) - (i2 - i1)
        if tag not in ("insert", "replace") or inserted <= 0:
            continue
        scripts_words_here = {_without_apostrophes(word) for word in ref[max(i1 - 1, 0):i2 + 1]}
        delivery = 0
        for j in range(j1, j2):
            run = stammer_run.get(j)
            if run is not None and run not in counted_runs and _without_apostrophes(hyp[j]) in scripts_words_here:
                counted_runs.add(run)
                delivery += 1
            elif hyp[j] in VOCALISATIONS:
                delivery += 1
        given_back += min(delivery, inserted)
    return given_back


def _without_apostrophes(word: str) -> str:
    """A script's curly "It’s" is "its" once normalised, and a recognizer writes "it's": the same word."""
    return word.replace("'", "")


def _stammer_runs(words: list[str]) -> dict[int, int]:
    """Each position that sits in a run of one word said two or more times in a row, mapped to the run's first
    position."""
    runs: dict[int, int] = {}
    start = 0
    for j in range(1, len(words) + 1):
        if j < len(words) and words[j] == words[start]:
            continue
        if j - start >= 2:
            runs.update({k: start for k in range(start, j)})
        start = j
    return runs
