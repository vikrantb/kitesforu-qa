"""The gate's number-spelling count reads tokens the way the producer's pronunciation check makes them.

``kitesforu_qa.number_spelling.normalised_words`` mirrors ``stages/audio/quality/pronunciation._normalize_words`` and
the gate's spoken-words fixtures carry the producer's insertion counts as literals. Both drift silently when the
producer changes, so this file runs the producer's own ``_normalize_words`` and ``compute_wer`` under the workers
interpreter, on a ``git archive`` of kitesforu-workers ``origin/main`` (the ``workers_src`` fixture). It SKIPS, and says
so, only when that checkout or interpreter is absent. Synthetic text; offline and $0.
"""
from __future__ import annotations

import json
import subprocess

import pytest
from producer_tree import workers_python
from test_the_acceptance_gate_hears_words_the_script_never_had import (
    DIGITS_TURNS,
    SAID_EXACTLY,
    SAID_INVENTED_YEARS,
    SAID_THE_NUMBER_THREE_TIMES,
    SAID_WITH_A_CLAUSE,
)

from kitesforu_qa.number_spelling import normalised_words

#: Run under the workers interpreter: the producer's tokens for each text, and its counts for each fixture.
_PRODUCER_PROBE = r'''
import json, sys, warnings
sys.path.insert(0, sys.argv[1])
warnings.simplefilter("ignore")
from workers.stages.audio.quality.pronunciation import _normalize_words, compute_wer
probe = json.loads(sys.stdin.read())
print(json.dumps({
    "tokens": [_normalize_words(text) for text in probe["texts"]],
    "counts": {name: [compute_wer(probe["reference"], heard)[k] for k in ("insertions", "n_ref")]
               for name, heard in probe["heard"].items()},
}))
'''

TEXTS = [
    "In 2026 the library lent 1,234 books, up 1.5% on the year before.",
    "Twenty-two people — don't panic! It's $5 (or €4.50); 21st-century café “quotes” & ‘more’…",
    "HOST: Well... we'd say 3,500 isn't 42%; e.g. 10:30 a.m. #1 _under_score_ naïve",
    "मानसून कैसे बनता है? one–two three—four",
]
#: The gate fixtures' literal producer counts: ``(insertions, words in the reference)``.
FIXTURE_COUNTS = {"exact": (SAID_EXACTLY, 16), "clause": (SAID_WITH_A_CLAUSE, 26),
                  "three-times": (SAID_THE_NUMBER_THREE_TIMES, 28), "invented-years": (SAID_INVENTED_YEARS, 26)}


@pytest.fixture(scope="module")
def producer(workers_src) -> dict:
    py = workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
    reference = "\n".join(f"{t['speaker']}: {t['text']}" for t in DIGITS_TURNS)
    probe = {"texts": TEXTS, "reference": reference, "heard": {k: v[0] for k, v in FIXTURE_COUNTS.items()}}
    run = subprocess.run([py, "-I", "-c", _PRODUCER_PROBE, workers_src], input=json.dumps(probe),
                         capture_output=True, text=True, timeout=180)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_the_tokens_are_the_producers_own(producer):
    assert len(producer["tokens"]) == len(TEXTS) and all(producer["tokens"]), "positive control: the producer tokenised"
    for text, theirs in zip(TEXTS, producer["tokens"], strict=True):
        assert normalised_words(text) == theirs, text


@pytest.mark.parametrize("name", sorted(FIXTURE_COUNTS))
def test_the_gate_fixtures_carry_the_producers_counts(producer, name):
    assert producer["counts"][name] == [FIXTURE_COUNTS[name][1], 29], name
