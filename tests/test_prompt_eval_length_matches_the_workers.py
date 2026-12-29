"""The eval's length budget is the one kitesforu-workers hands its author, row by row.

``prompt_eval/length_budget.py`` mirrors ``common/word_budget.compute_word_budget`` and the default planned non-speech
because this repo does not import the workers. A mirror that drifts does not fail: it reports every on-budget output as
off-budget. So this file calls the producer's own functions under the workers interpreter, on a ``git archive`` of
kitesforu-workers ``origin/main`` (the ``workers_src`` fixture), for every audio row in ``eval_set/rows.yaml``, and
compares target, floor and ceiling. It SKIPS, and says so, only when that checkout or interpreter is absent.

The short pace boost and the streaming blend flags are cleared, as they are unset on the serving audio worker.
Offline and $0.
"""
from __future__ import annotations

import json
import os
import subprocess

import pytest
from producer_tree import workers_python

from kitesforu_qa.prompt_eval import length_budget
from kitesforu_qa.prompt_eval.rows import load_rows

#: Run under the workers interpreter: the producer's constants, and its budget for each row at its default plan.
_WORKERS_BUDGET_PROBE = r'''
import json, sys, warnings
sys.path.insert(0, sys.argv[1])
warnings.simplefilter("ignore")
from workers.common import word_budget as wb
from workers.stages.audio.planned_silence import planned_non_speech_s
rows = json.loads(sys.stdin.read())
out = {"constants": {name: getattr(wb, name) for name in (
    "FALLBACK_PACE_WPM", "_TOLERANCE", "_SHORT_RENDER_WPM", "_SHORT_WORDS_PER_MINUTE", "_SHORT_TOLERANCE",
    "_SHORT_ABS_CEILING_WPM", "_SHORT_BAND_MAX_SECONDS", "_SHORT_BIAS_FROM_SECONDS")}, "rows": {}}
for row_id, minutes, short in rows:
    ask_s = minutes * 60.0
    non_speech = planned_non_speech_s(ask_s, audio_config=None, preferences=None)
    b = wb.compute_word_budget(minutes, short_form=short, non_speech_s=non_speech)
    out["rows"][row_id] = {"ask_s": round(ask_s), "non_speech_s": non_speech,
                           "budget": [b.target, b.floor, b.ceiling]}
print(json.dumps(out))
'''

_FLAGS_UNSET_ON_SERVING = ("ENABLE_SHORT_FORM_PACE_BOOST", "ENABLE_STREAMING_CONTEXT_BLEND")
_UNASKED = "unasked-by-a-public-row-"


@pytest.fixture(scope="module")
def workers_numbers(workers_src) -> dict:
    py = workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
    audio_rows = [[r.id, r.length.minutes, r.is_short_video] for r in load_rows() if r.length.minutes is not None]
    assert len(audio_rows) >= 20, "positive control: the eval set's audio rows were read"
    # Lengths only the private rows ask for are pinned too, as episodes, under an id no public row can carry.
    asked = {round(minutes * 60.0) for _, minutes, _ in audio_rows}
    audio_rows += [[f"{_UNASKED}{s}", s / 60.0, False]
                   for s in sorted(set(length_budget.PLANNED_NON_SPEECH_S) - asked)]
    env = {k: v for k, v in os.environ.items() if k not in _FLAGS_UNSET_ON_SERVING}
    probe = subprocess.run([py, "-I", "-c", _WORKERS_BUDGET_PROBE, workers_src], input=json.dumps(audio_rows),
                           capture_output=True, text=True, timeout=180, env=env)
    assert probe.returncode == 0, probe.stderr[-2000:]
    got = json.loads(probe.stdout.strip().splitlines()[-1])
    assert len(got["rows"]) == len(audio_rows)
    return got


def test_the_mirrored_constants_are_the_workers_own(workers_numbers):
    c = workers_numbers["constants"]
    assert length_budget.FALLBACK_PACE_WPM == c["FALLBACK_PACE_WPM"]
    assert length_budget.EPISODE_TOLERANCE == c["_TOLERANCE"]
    assert length_budget.SHORT_RENDER_WPM == c["_SHORT_RENDER_WPM"]
    assert length_budget.SHORT_WORDS_PER_MINUTE == c["_SHORT_WORDS_PER_MINUTE"]
    assert length_budget.SHORT_TOLERANCE == c["_SHORT_TOLERANCE"]
    assert length_budget.SHORT_ABS_CEILING_WPM == c["_SHORT_ABS_CEILING_WPM"]
    assert length_budget.SHORT_BAND_MAX_SECONDS == c["_SHORT_BAND_MAX_SECONDS"]
    assert length_budget.SHORT_BIAS_FROM_SECONDS == c["_SHORT_BIAS_FROM_SECONDS"]


def test_every_rows_planned_non_speech_is_the_workers_own(workers_numbers):
    for row_id, w in workers_numbers["rows"].items():
        assert w["ask_s"] in length_budget.PLANNED_NON_SPEECH_S, (
            f"{row_id}: add {w['ask_s']}: {w['non_speech_s']!r} to PLANNED_NON_SPEECH_S")
        assert length_budget.PLANNED_NON_SPEECH_S[w["ask_s"]] == pytest.approx(w["non_speech_s"], abs=1e-9), row_id


def test_a_length_only_private_rows_ask_for_is_pinned_too(workers_numbers):
    unasked = [row_id for row_id in workers_numbers["rows"] if row_id.startswith(_UNASKED)]
    assert f"{_UNASKED}1140" in unasked, "positive control: the private 19-minute length reached the probe"


def test_every_rows_target_floor_and_ceiling_are_the_workers_own(workers_numbers):
    rows = {r.id: r for r in load_rows()}
    mismatched = {}
    for row_id, w in workers_numbers["rows"].items():
        if row_id.startswith(_UNASKED):
            continue
        b = length_budget.word_budget(rows[row_id])
        if [b.target, b.floor, b.ceiling] != w["budget"]:
            mismatched[row_id] = {"workers": w["budget"], "eval": [b.target, b.floor, b.ceiling]}
    assert not mismatched, mismatched
    assert any(rows[r].is_short_video for r in workers_numbers["rows"]), "positive control: a born-short row was compared"
