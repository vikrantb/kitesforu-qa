"""Lists capitalised names in an output that its material never mentions (a measurement, never a gate).

This is a capitalised-word diff, not named-entity recognition, and it is crude on purpose:
- it also counts places, brands, titles of works and other proper nouns, not only people;
- it skips a capitalised word that starts a sentence or a quote, so a name in that position is missed unless it
  is followed by another capitalised word ("Alexander Fleming grew…" is caught as Fleming);
- a name spelled differently from the material ("Fleming's" vs "Fleming" is handled; "Flemming" is not) counts;
- it sees nothing in a script without letter case (Hindi, for example).
A name counts as sourced when every word of it appears in the material, or it is one of the output's own speaker
labels (the cast the writer was given).
"""
from __future__ import annotations

import re

_TOKEN = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
_TITLES = frozenset({"mr", "mrs", "ms", "dr", "prof", "professor", "sir", "dame", "st", "captain", "president"})
_NOT_NAMES = frozenset({
    "i'm", "i've", "i'd", "i'll", "okay", "ok",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december",
})
_SENTENCE_OPENERS = set('.!?:;"“‘\'(—–-\n')


def _is_capitalised(token: str) -> bool:
    """Starts upper-case and has a lower-case letter, so acronyms (AI, DNA) and the pronoun I are left out."""
    return token[0].isupper() and any(ch.islower() for ch in token)


def _bare(token: str) -> str:
    word = token.lower().replace("’", "'")
    return word[:-2] if word.endswith("'s") else word


def _starts_sentence(text: str, start: int) -> bool:
    before = text[:start].rstrip(" \t")
    if not before:
        return True
    if before[-1] in _SENTENCE_OPENERS:
        previous = _TOKEN.findall(before[-12:])
        return not (before[-1] == "." and previous and previous[-1].lower() in _TITLES)
    return False


def capitalised_runs(text: str) -> list[list[str]]:
    """Runs of capitalised words joined only by spaces, with an unknowable sentence-initial word dropped."""
    runs: list[list[str]] = []
    current: list[tuple[str, int]] = []
    last_end = -1
    for match in _TOKEN.finditer(text):
        token = match.group()
        gap = text[last_end:match.start()]
        joined = bool(current) and (gap == " " or (gap == ". " and _bare(current[-1][0]) in _TITLES))
        if _is_capitalised(token) and _bare(token) not in _NOT_NAMES:
            if not joined:
                if current:
                    runs.append(_trim(text, current))
                current = []
            current.append((token, match.start()))
        else:
            if current:
                runs.append(_trim(text, current))
            current = []
        last_end = match.end()
    if current:
        runs.append(_trim(text, current))
    return [run for run in runs if run]


def _trim(text: str, run: list[tuple[str, int]]) -> list[str]:
    words = [token for token, _ in run]
    if _starts_sentence(text, run[0][1]):
        words = words[1:]
    return words


def unsourced_names(text: str, material: str, speakers: frozenset[str] = frozenset()) -> list[str]:
    """Distinct names in ``text`` with a word the material lacks, in first-seen order."""
    known = {_bare(word) for word in _TOKEN.findall(material)}
    cast = {_bare(word) for speaker in speakers for word in _TOKEN.findall(speaker)}
    found: list[str] = []
    for run in capitalised_runs(text):
        words = [w for w in run if _bare(w) not in _TITLES]
        if not words or all(_bare(w) in known or _bare(w) in cast for w in words):
            continue
        name = " ".join(run)
        if name not in found:
            found.append(name)
    return found
