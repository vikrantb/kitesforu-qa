"""Measures an output's length against the word budget kitesforu-workers hands its author for the row (a measurement,
never a gate).

The arithmetic is the workers' ``common/word_budget.compute_word_budget(minutes, short_form=row.is_short_video,
non_speech_s=...)``: an eval row names no voice, so the pace is the workers' one fallback pace
(``FALLBACK_PACE_WPM``), and the non-speech is what the workers plan for a take of that length when no job config is
known (``stages/audio/planned_silence.planned_non_speech_s(ask_s, audio_config=None, preferences=None)``, the call
the architect's director makes). A born-short is budgeted at that pace times 165/157 with a ±10% band and the two
short ceilings; an episode at the pace with a ±15% band. The short pace boost is off, as on the serving audio worker.

This repo does not import the workers. ``tests/test_prompt_eval_length_matches_the_workers.py`` calls the workers' own
functions under the workers interpreter for every row and goes red when a number here stops matching theirs. A job
whose config opts into an intro or a music bed carries more non-speech than the default plan, so its real target is
a few words lower than this one.

A writeup's budget is its row's word count (the writeup worker's ``target_words``). That worker states no band, so a
writeup is measured with the episode's ±15%.
"""
from __future__ import annotations

from dataclasses import dataclass

from .rows import EvalRow

# kitesforu-workers common/word_budget.py, pinned by tests/test_prompt_eval_length_matches_the_workers.py.
FALLBACK_PACE_WPM = 128
EPISODE_TOLERANCE = 0.15
SHORT_RENDER_WPM = 157
SHORT_WORDS_PER_MINUTE = 165
SHORT_TOLERANCE = 0.10
SHORT_ABS_CEILING_WPM = 196
SHORT_BAND_MAX_SECONDS = 90.0
#: A short of under this length is aimed at its voice's own pace: the bias above keeps longer ones over 61 seconds.
SHORT_BIAS_FROM_SECONDS = 60.0

#: Seconds of non-speech the workers plan around a take of each asked length (in seconds) when no job config is
#: known: ``planned_non_speech_s(ask_s, audio_config=None, preferences=None)``. One entry per length the eval set
#: asks for, including the private rows' lengths (132 and 1140), every entry pinned by the same test, which also
#: refuses a public row whose length has no entry.
PLANNED_NON_SPEECH_S: dict[int, float] = {
    36: 0.91, 45: 5.615, 60: 8.775, 132: 11.505, 300: 18.785, 480: 26.065, 600: 31.07, 900: 43.81, 1080: 51.545,
    1140: 53.82,
}


@dataclass(frozen=True)
class WordBudget:
    target: int
    floor: int
    ceiling: int


def word_count(text: str) -> int:
    """Whitespace-separated tokens holding a letter or digit: language-agnostic for scripts that use spaces
    (a regex word class splits Devanagari at its vowel signs)."""
    return sum(1 for token in text.split() if any(ch.isalnum() for ch in token))


def word_band(target: int, tolerance: float) -> tuple[int, int]:
    """``(floor, ceiling)`` around a word target, as the workers' ``word_band`` derives it."""
    t = max(1, int(target))
    return max(1, int(round(t * (1.0 - tolerance)))), max(t, int(round(t * (1.0 + tolerance))))


def planned_non_speech_s(row: EvalRow) -> float:
    assert row.length.minutes is not None
    ask_s = round(row.length.minutes * 60.0)
    if ask_s not in PLANNED_NON_SPEECH_S:
        raise ValueError(f"{row.id}: no planned non-speech for a {ask_s} s ask. Add the workers' "
                         f"planned_non_speech_s({ask_s}.0, audio_config=None, preferences=None) to "
                         "PLANNED_NON_SPEECH_S (tests/test_prompt_eval_length_matches_the_workers.py prints it)")
    return PLANNED_NON_SPEECH_S[ask_s]


def audio_word_budget(minutes: float, *, short_form: bool, non_speech_s: float) -> WordBudget:
    """The workers' ``compute_word_budget(minutes, short_form, non_speech_s=...)`` at the fallback pace, with the
    same order of operations so the two round alike at a half word."""
    voice_wpm = float(FALLBACK_PACE_WPM)
    words_per_minute = voice_wpm * (SHORT_WORDS_PER_MINUTE / SHORT_RENDER_WPM) if short_form else voice_wpm
    target_s = minutes * 60.0
    speech_s = target_s - max(0.0, non_speech_s)
    if speech_s <= 0:
        speech_s = target_s
    target = max(1, int(round(speech_s / 60.0 * words_per_minute)))
    band_cap = int(round(SHORT_BAND_MAX_SECONDS / 60.0 * voice_wpm)) if short_form else None
    if band_cap is not None:
        target = min(target, band_cap)
    floor, ceiling = word_band(target, SHORT_TOLERANCE if short_form else EPISODE_TOLERANCE)
    if band_cap is not None:
        abs_ceiling_wpm = voice_wpm * (SHORT_ABS_CEILING_WPM / SHORT_RENDER_WPM)
        ceiling = min(ceiling, max(target, int(round(minutes * abs_ceiling_wpm))), band_cap)
        if target_s < SHORT_BIAS_FROM_SECONDS:
            target = max(floor, int(round(target * SHORT_RENDER_WPM / SHORT_WORDS_PER_MINUTE)))
    return WordBudget(target=target, floor=floor, ceiling=ceiling)


def word_budget(row: EvalRow) -> WordBudget:
    if row.length.words is not None:
        floor, ceiling = word_band(row.length.words, EPISODE_TOLERANCE)
        return WordBudget(target=row.length.words, floor=floor, ceiling=ceiling)
    assert row.length.minutes is not None
    return audio_word_budget(row.length.minutes, short_form=row.is_short_video,
                             non_speech_s=planned_non_speech_s(row))


@dataclass(frozen=True)
class LengthMeasure:
    words: int
    budget: WordBudget

    @property
    def target_words(self) -> int:
        return self.budget.target

    @property
    def ratio(self) -> float:
        return self.words / self.budget.target

    @property
    def inside_band(self) -> bool:
        return self.budget.floor <= self.words <= self.budget.ceiling


def measure_length(row: EvalRow, spoken_text: str) -> LengthMeasure:
    return LengthMeasure(words=word_count(spoken_text), budget=word_budget(row))
