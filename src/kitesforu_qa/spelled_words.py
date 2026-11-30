"""Finds the script words a master voices letter by letter, as a speech recognizer heard them.

A voice can read a short name or an all-caps word as an initialism: "Mara." as "M-A-R-A", "HAB SEAL" as "H-A-B".
The pronunciation check scores those letters as insertions, under a floor when the word is short, so no finding names
them, and a listener hears a name spelled out. A run of two or more single letters the recognizer wrote, inside a
stretch where the master departs from the script, is read left to right as the script words of that stretch (or the
words beside it) it spells, longest first, so two words spelled back to back ("H-A-B-S-E-A-L") are both found; a
letter that starts no such word is skipped. Tokens are normalised as ``number_spelling`` does (dashes to spaces).
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Iterable

from kitesforu_qa.number_spelling import normalised_words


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
