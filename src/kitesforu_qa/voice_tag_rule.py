"""The bracket tags a line may be sent to the voice that speaks it: the producer's rule, read on the text that was sent.

kitesforu-workers ``tts/voice_tag_budget.py`` is the rule every tag-keeping TTS adapter (Inworld, ElevenLabs v3)
applies to the text it sends, and it says the qa gate keeps its own copy, read on ``tts_segment_logs[].text_sent``.
This is that copy (workers 445cc8c28):

* A restrained piece (non-fiction that informs) opens every turn on a word, and carries at most a breath between two
  sentences: no sigh, laugh, fear or emotion tag anywhere. A piece that is not restrained keeps the tag that leads a
  line.
* On every provider and in every register, a breath stands between two sentences: never before a turn's first word,
  never inside a sentence.
* Inworld 1.5 (``inworld-tts-1*``, the default when a row names no model) is never sent a breath or a sigh: it voices
  each as a syllable.
* A breath or a sigh is a tag that names only that sound (``[breath]``, ``[deep breath]``, ``[sighs heavily]``); a
  direction that mentions one (``[breathless]``, ``[out of breath]``) is an emotion tag.

One deliberate difference: a sentence ends here at an end mark unless a period runs on into a lower-case word. The
producer also keeps a sentence open after a title, an abbreviation or an initial ("Dr. Smith", "e.g. Paris"), so this
copy reads every sentence end the producer reads and a few more, and never flags a breath the producer sends. A breath
after "Dr." before a capital, which the producer strips, is not flagged here.

Pure, deterministic, no I/O.
"""
from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"\[[^\[\]\n]*\]|[^\s\[\]]+")
_WORD_CHAR_RE = re.compile(r"\w")
_OPENERS_RE = re.compile(r"^[\"'“‘(\[]+")
#: The marks that end a sentence in the scripts the narration is written in (workers ``sentence_end.END_MARKS``).
_END_MARKS = frozenset(".!?।॥؟۔。！？")
#: The closing quotes and brackets that may follow a word's end mark.
_CLOSERS = "\"'”’)]"

_BREATH_WORDS = frozenset({
    "breath", "breaths", "breathe", "breathes", "breathing",
    "inhale", "inhales", "inhaling", "exhale", "exhales", "exhaling",
})
_SIGH_WORDS = frozenset({"sigh", "sighs", "sighing"})
#: The words that may stand with a breath or a sigh in a tag that still names only that sound.
_SOUND_MODIFIERS = frozenset({
    "a", "big", "deep", "deeply", "heavy", "heavily", "in", "long", "loud", "out", "quick", "quickly",
    "sharp", "sharply", "shaky", "short", "slow", "slowly", "small", "soft", "softly", "take", "takes",
})
_SYLLABLE_MODEL_PREFIXES = ("inworld-tts-1",)
_DEFAULT_INWORLD_MODEL = "inworld-tts-1.5-max"


def _is_tag(token: str) -> bool:
    return token.startswith("[") and token.endswith("]")


def _is_spoken(token: str) -> bool:
    return not _is_tag(token) and bool(_WORD_CHAR_RE.search(token))


def _names_only(tag: str, sound_words: frozenset) -> bool:
    words = tag.strip("[] ").lower().replace("-", " ").split()
    named = [w for w in words if w not in _SOUND_MODIFIERS]
    return len(named) == 1 and named[0] in sound_words


def is_breath(tag: str) -> bool:
    """Whether ``tag`` names a breath and nothing but how it is drawn."""
    return _names_only(tag, _BREATH_WORDS)


def is_sigh(tag: str) -> bool:
    """Whether ``tag`` names a sigh and nothing but how it is made."""
    return _names_only(tag, _SIGH_WORDS)


def voices_breath_as_a_syllable(provider: str, model: str | None) -> bool:
    """Whether the model a row rendered on voices a breath or a sigh tag as a syllable (Inworld 1.5)."""
    if str(provider or "").lower() != "inworld":
        return False
    return str(model or _DEFAULT_INWORLD_MODEL).startswith(_SYLLABLE_MODEL_PREFIXES)


def _starts_in_lower_case(word: str) -> bool:
    return word[0].islower() and not word[1:2].isupper()


def _ends_a_sentence(word: str, following: str) -> bool:
    """Whether a sentence ends after ``word`` when ``following`` is the next spoken word (module docstring: a superset
    of the producer's sentence ends)."""
    last = word.rstrip(_CLOSERS)
    if last[-1:] not in _END_MARKS:
        return False
    if not last.endswith("."):
        return True
    nxt = _OPENERS_RE.sub("", following)
    return not (nxt and _starts_in_lower_case(nxt) and following[0] not in "([")


def _sentence_ended_before(tokens: list[str]) -> list[bool]:
    following: list[str | None] = [None] * len(tokens)
    upcoming: str | None = None
    for i in range(len(tokens) - 1, -1, -1):
        if _is_spoken(tokens[i]):
            upcoming = tokens[i]
        following[i] = upcoming
    ended: list[bool] = []
    last, spoken_seen = "", False
    for i, token in enumerate(tokens):
        nxt = following[i]
        ended.append(bool(spoken_seen and last and nxt and _ends_a_sentence(last, nxt)))
        if not _is_tag(token):
            last = token
            spoken_seen = spoken_seen or _is_spoken(token)
    return ended


def tag_violations(text: str, *, provider: str, model: str | None = None, restrained: bool) -> list[str]:
    """Each tag in ``text`` the rule does not allow, as ``"<tag>: <reason>"``, in order; empty for a line the
    producer's adapter would send unchanged, and for a line with no spoken word."""
    tokens = [m.group(0) for m in _TOKEN_RE.finditer(text or "")]
    first_word = next((i for i, t in enumerate(tokens) if _is_spoken(t)), None)
    if first_word is None:
        return []
    syllables = voices_breath_as_a_syllable(provider, model)
    between_sentences = _sentence_ended_before(tokens)
    out = []
    for i, token in enumerate(tokens):
        if not _is_tag(token):
            continue
        reason = None
        if is_breath(token):
            if i < first_word:
                reason = "a breath before the turn's first word"
            elif not between_sentences[i]:
                reason = "a breath inside a sentence"
        elif i < first_word and restrained:
            reason = "a tag before the turn's first word"
        elif restrained:
            reason = "a restrained piece carries only a breath between sentences"
        if reason is None and syllables and (is_breath(token) or is_sigh(token)):
            reason = "this model voices it as a syllable"
        if reason:
            out.append(f"{token}: {reason}")
    return out
