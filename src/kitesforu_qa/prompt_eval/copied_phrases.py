"""Counts the phrases our own prompts hand a writer that outputs were found to copy (a measurement, never a gate).

The list is ``eval_set/copied_phrases.yaml``, seeded from the 2026-11-26 prompt-architecture census. It is not
``scorecard/banned_openers.py``: that mirrors the openers one short-form prompt bans, anchored to a hook's start;
this counts a template phrase anywhere in an output, whichever prompt handed it over.

Matching is case-insensitive, with curly quotes made straight and every dash written as a spaced em dash, so
"Wait– that" and "wait — that" are the same text. A ``text`` entry matches as whole words; a ``pattern`` entry is
a regular expression over the normalised text.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

from .rows import REPO_ROOT

DEFAULT_PHRASES_FILE = REPO_ROOT / "eval_set" / "copied_phrases.yaml"

_DASHES = re.compile(r"\s*(?:—|–|--)\s*|\s+-\s+")
_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})


def normalise(text: str) -> str:
    return re.sub(r"[ \t]+", " ", _DASHES.sub(" — ", text.translate(_QUOTES).lower()))


@dataclass(frozen=True)
class CopiedPhrase:
    name: str
    regex: re.Pattern
    source: str


class PhraseError(ValueError):
    """The copied-phrase file cannot be read as a phrase list."""


def load_phrases(path: Path = DEFAULT_PHRASES_FILE) -> list[CopiedPhrase]:
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise PhraseError(f"{path}: not YAML: {exc}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise PhraseError(f"{path}: not a readable file ({exc})") from exc
    entries = doc.get("phrases") if isinstance(doc, dict) else None
    if not isinstance(entries, list) or not entries:
        raise PhraseError(f"{path}: expected {{phrases: [...]}}")
    phrases = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("source"), str):
            raise PhraseError(f"{path}: every phrase needs a source; got {entry!r}")
        if isinstance(entry.get("text"), str) == isinstance(entry.get("pattern"), str):
            raise PhraseError(f"{path}: give a phrase exactly one of text or pattern; got {entry!r}")
        if isinstance(entry.get("text"), str):
            literal = normalise(entry["text"]).strip()
            start = r"(?<!\w)" if literal[:1].isalnum() else ""
            end = r"(?!\w)" if literal[-1:].isalnum() else ""
            phrases.append(CopiedPhrase(literal, re.compile(start + re.escape(literal) + end), entry["source"]))
        else:
            try:
                regex = re.compile(entry["pattern"])
            except re.error as exc:
                raise PhraseError(f"{path}: pattern {entry['pattern']!r} is not a regular expression: {exc}") from exc
            phrases.append(CopiedPhrase(entry["pattern"], regex, entry["source"]))
    return phrases


def count_copied_phrases(text: str, phrases: list[CopiedPhrase]) -> Counter:
    """How often each phrase occurs in ``text``; phrases that never occur are absent from the counter."""
    normalised = normalise(text)
    counts: Counter = Counter()
    for phrase in phrases:
        hits = len(phrase.regex.findall(normalised))
        if hits:
            counts[phrase.name] = hits
    return counts
