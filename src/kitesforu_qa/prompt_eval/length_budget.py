"""Measures an output's length against its row's word budget (a measurement, never a gate).

The pace mirrors kitesforu-workers ``common/word_budget.py`` (this repo does not import the workers):
``_WORDS_PER_MINUTE = 80`` for an episode, ``_SHORT_WORDS_PER_MINUTE = 165`` for a born-short, and the
``_TOLERANCE = 0.15`` band. The workers also subtract non-speech seconds (intro, outro) from an episode's
target; this mirror does not, so an episode's target here reads a little high. A writeup's budget is its row's
word count (the writeup worker's ``target_words``).
"""
from __future__ import annotations

from dataclasses import dataclass

from .rows import EvalRow

EPISODE_WORDS_PER_MINUTE = 80
SHORT_WORDS_PER_MINUTE = 165
TOLERANCE = 0.15


def word_count(text: str) -> int:
    """Whitespace-separated tokens holding a letter or digit: language-agnostic for scripts that use spaces
    (a regex word class splits Devanagari at its vowel signs)."""
    return sum(1 for token in text.split() if any(ch.isalnum() for ch in token))


def target_words(row: EvalRow) -> int:
    if row.length.words is not None:
        return row.length.words
    assert row.length.minutes is not None
    pace = SHORT_WORDS_PER_MINUTE if row.is_short_video else EPISODE_WORDS_PER_MINUTE
    return max(1, round(row.length.minutes * pace))


@dataclass(frozen=True)
class LengthMeasure:
    words: int
    target_words: int

    @property
    def ratio(self) -> float:
        return self.words / self.target_words

    @property
    def inside_band(self) -> bool:
        return 1.0 - TOLERANCE <= self.ratio <= 1.0 + TOLERANCE


def measure_length(row: EvalRow, spoken_text: str) -> LengthMeasure:
    return LengthMeasure(words=word_count(spoken_text), target_words=target_words(row))
