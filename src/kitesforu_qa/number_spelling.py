"""Counts the words a speech recognizer adds by spelling out a number that its reference writes in digits.

A script that writes "1,234" or "1.5%" is one token to the producer's pronunciation check (``stages/audio/quality/
pronunciation.py`` strips punctuation, so "1234" and "15"); a recognizer that hears "one thousand two hundred thirty
four" scores one substitution and five insertions against it. Those insertions are the script's own words said
aloud, not words the master invented. The tokens here are normalised as the producer normalises them, and the two
texts are aligned the way the producer's edit count would pair them: only a differing stretch whose reference side
holds a digit and whose heard side holds spelled-out number words counts, and never more than that stretch inserted.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_NUMBER_WORDS = frozenset((
    "zero oh one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million "
    "billion trillion point percent dollar dollars cent cents first second third fourth fifth sixth seventh eighth "
    "ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth "
    "twentieth thirtieth fortieth fiftieth sixtieth seventieth eightieth ninetieth hundredth thousandth millionth"
).split())


def normalised_words(text: str) -> list[str]:
    """Lowercase, dashes to spaces, punctuation but apostrophes dropped: the producer's ``_normalize_words``."""
    text = re.sub(r"[—–\-]", " ", text.lower())
    return re.sub(r"[^\w\s']", "", text).split()


def _spelled_number_words(words: list[str]) -> int:
    """Number words in ``words``, with an "and" counted only between two of them ("one hundred and five")."""
    count = 0
    for i, word in enumerate(words):
        if word in _NUMBER_WORDS:
            count += 1
        elif word == "and" and 0 < i < len(words) - 1 and words[i - 1] in _NUMBER_WORDS \
                and words[i + 1] in _NUMBER_WORDS:
            count += 1
    return count


def spelled_number_insertions(reference: str, heard: str) -> int:
    """The insertions in ``heard`` against ``reference`` that are a digit-written number spelled out in words."""
    ref, hyp = normalised_words(reference), normalised_words(heard)
    extra = 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ref, hyp, autojunk=False).get_opcodes():
        if tag != "replace":
            continue
        digits = sum(1 for word in ref[i1:i2] if any(ch.isdigit() for ch in word))
        if not digits:
            continue
        spelled = _spelled_number_words(hyp[j1:j2])
        extra += max(0, min(spelled - digits, (j2 - j1) - (i2 - i1)))
    return extra
