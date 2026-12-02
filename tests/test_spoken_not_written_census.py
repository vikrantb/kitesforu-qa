"""The spoken-not-written census counts what the gate flags, and never counts a job it could not judge.

Synthetic jobs only.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def census():
    spec = importlib.util.spec_from_file_location("spoken_not_written_census", _SCRIPTS / "spoken_not_written_census.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _job(user="u1", script="The moon pulls the sea.", heard="The moon pulls the sea.", **pron):
    counts = {"enabled": True, "skipped": False, "insertions": 0, "word_count_reference": 60, "transcript": heard}
    return {"user_id": user, "outputs": {"script": {"dialogue": [{"speaker": "A", "text": script}]}},
            "stages": {"job-audio": {"qa": {"pronunciation": {**counts, **pron}}}}}


def test_a_clean_job_is_judged_and_not_flagged(census):
    users = census.summarize([("a" * 12, _job())])["users"]
    assert (users["scanned"], users["judged"], users["spoken_not_written"], users["flagged"]) == (1, 1, 0, [])


def test_extra_words_are_flagged_by_the_gate_itself(census):
    users = census.summarize([("abcdefghij", _job(insertions=13))])["users"]
    assert users["spoken_not_written"] == 1
    assert [r["job"] for r in users["flagged"]] == ["abcdefgh"]


def test_a_spelled_name_is_counted(census):
    job = _job(script="Mara walked home alone.", heard="M-A-R-A walked home alone.")
    users = census.summarize([("abcdefghij", job)])["users"]
    assert users["spelled_out"] == 1


@pytest.mark.parametrize("pron", [{"skipped": True}, {"enabled": False}, {"transcript": ""},
                                  {"word_count_reference": 0}])
def test_a_job_with_nothing_to_judge_is_scanned_only(census, pron):
    users = census.summarize([("a" * 12, _job(insertions=13, **pron))])["users"]
    assert (users["scanned"], users["judged"], users["spoken_not_written"]) == (1, 0, 0)


def test_our_own_test_traffic_is_counted_apart(census):
    groups = census.summarize([("a" * 12, _job(user="test_user_1", insertions=13)), ("b" * 12, _job())])
    assert (groups["test"]["spoken_not_written"], groups["users"]["spoken_not_written"]) == (1, 0)
    assert (groups["test"]["judged"], groups["users"]["judged"]) == (1, 1)


def test_one_busy_account_is_one_owner(census):
    users = census.summarize([("a" * 12, _job()), ("b" * 12, _job()), ("c" * 12, _job(user="u2"))])["users"]
    assert (users["scanned"], users["owners"]) == (3, 2)
