"""Finds the script words a master voices letter by letter, as a speech recognizer heard them.

A voice can read a short name or an all-caps word as an initialism: "Mara." as "M-A-R-A", "ZUL PRAX" as "Z-U-L".
The pronunciation check scores those letters as insertions, under a floor when the word is short, so no finding names
them, and a listener hears a name spelled out. A run of two or more single letters the recognizer wrote, inside a
stretch where the master departs from the script, is read left to right as the script words of that stretch (or the
words beside it) it spells, longest first, so two words spelled back to back ("Z-U-L-P-R-A-X") are both found; a
letter that starts no such word is skipped. Tokens are normalised as ``number_spelling`` does (dashes to spaces).

Some words are meant to be heard as letters (``letter_readings``): one the script writes as letters ("A/B", "I/O",
"U.S."), and an all-caps token of two to five letters, which the producer's acronym pass spells before any voice
reads it ("BFS" to "B.F.S."; ``kitesforu-workers`` ``script_normalizer.transform_acronym_spell_out``, run by
``tts_dispatcher`` on every line) unless it is one the pass leaves whole (``SAID_AS_WORDS``).
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Iterable

from kitesforu_qa.number_spelling import normalised_words

#: The all-caps tokens the producer's acronym pass leaves whole, so a voice says them as words: its
#: ``DEFAULT_ACRONYMS_AS_WORDS`` and ``EMPHASIS_CAPS_WORDS`` (caps a writer used for stress), and the five it skips by
#: name (AM, PM, OK, BC, AD). Every other all-caps token of two to five letters it spells letter by letter.
SAID_AS_WORDS = frozenset({
    "NASA", "NATO", "AIDS", "SCUBA", "RADAR", "LASER", "OPEC", "UNICEF", "UNESCO", "PIN", "ZIP", "WIFI", "MODEM",
    "WHO", "WHAT", "WHEN", "WHERE", "WHY", "HOW", "WHICH",
    "ALL", "ANY", "BOTH", "EACH", "EVERY", "FEW", "LESS", "MANY", "MORE", "MOST", "MUCH", "NONE", "ONLY", "SOME",
    "VERY", "TOO", "HALF",
    "NOT", "NEVER", "YES",
    "NOW", "THEN", "SOON", "YET", "STILL", "FIRST", "LAST", "AGAIN",
    "THIS", "THAT", "THESE", "THOSE", "HERE", "THERE",
    "MUST", "WILL", "JUST", "EVEN", "SAME", "THAN", "REAL", "WHOLE",
    "AM", "PM", "OK", "BC", "AD",
})

#: Single letters joined by "/" or ".": "A/B", "I/O", "U.S.", "J.R.R.".
_WRITTEN_AS_LETTERS = re.compile(r"(?<![\w./])[A-Za-z](?:[./][A-Za-z])+\.?(?![\w/])")
#: The producer's acronym pattern (``script_normalizer._ACRONYM_RE``).
_ALL_CAPS = re.compile(r"\b[A-Z]{2,5}\b")


def spelled_words(turns: Iterable[str], heard: str) -> list[str]:
    """The script words in ``turns`` that ``heard`` spells out letter by letter, in the order heard."""
    ref: list[str] = []
    for text in turns:
        ref.extend(normalised_words(text))
    hyp = normalised_words(heard)
    found: list[str] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ref, hyp, autojunk=False).get_opcodes():
        if tag not in ("replace", "insert"):
            continue
        nearby = sorted({w for w in ref[max(0, i1 - 1):i2 + 1] if len(w) >= 2}, key=len, reverse=True)
        for run in _letter_runs(hyp[j1:j2]):
            found.extend(_words_spelled(run, nearby))
    return found


def letter_readings(turns: Iterable[str]) -> dict[str, str]:
    """The script words whose reading is their letters, normalised, each with how the script writes it: "letters" for
    letters joined by "/" or "." (A/B, U.S.), "caps" for an all-caps token the producer's acronym pass spells (BFS)."""
    readings: dict[str, str] = {}
    for text in turns:
        for token in _ALL_CAPS.findall(text):
            if token not in SAID_AS_WORDS:
                readings["".join(normalised_words(token))] = "caps"
        for token in _WRITTEN_AS_LETTERS.findall(text):
            readings["".join(normalised_words(token))] = "letters"
    return readings


def _words_spelled(run: list[str], words: list[str]) -> list[str]:
    """The words (longest first at each letter) that ``run`` spells back to back, skipping a letter that starts none."""
    letters, out, at = "".join(run), [], 0
    while at < len(letters):
        word = next((w for w in words if letters.startswith(w, at)), None)
        if word:
            out.append(word)
            at += len(word)
        else:
            at += 1
    return out


def _letter_runs(words: list[str]) -> list[list[str]]:
    """Each maximal run of two or more single-letter words."""
    runs, current = [], []
    for w in words + [""]:
        if len(w) == 1 and w.isalpha():
            current.append(w)
            continue
        if len(current) >= 2:
            runs.append(current)
        current = []
    return runs
