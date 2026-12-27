"""The spoken-not-written census counts what the gate flags, and never counts a job it could not judge.

Synthetic jobs only.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from kitesforu_qa.delivery_insertions import STAMMER_INJECTOR_RETIRED_AT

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


def _selected(doc: dict, fields: list[str]) -> dict:
    """``doc`` as Firestore's ``.select(fields)`` returns it: only the named paths, a backticked segment one key."""
    out: dict = {}
    for path in fields:
        keys = [k.strip("`") for k in re.findall(r"`[^`]+`|[^.]+", path)]
        node, copy = doc, out
        for key in keys[:-1]:
            if not isinstance(node, dict) or key not in node:
                break
            node, copy = node[key], copy.setdefault(key, {})
        else:
            if isinstance(node, dict) and keys[-1] in node:
                copy[keys[-1]] = node[keys[-1]]
    return out


#: Six-word-plus turns whose master is heard with two stammered openings and a laugh: 3 insertions, all delivery
#: while the producer's stammer injector ran, a laugh only after it.
_TURNS = [{"speaker": "Cook", "text": "It is not the oven I worry about tonight."},
          {"speaker": "Owner", "text": "Then close early with me before the rain."}]
_HEARD = "Heh, it, it is not the oven I worry about tonight. Then, then close early with me before the rain."
_AFTER = STAMMER_INJECTOR_RETIRED_AT + timedelta(hours=1)
_BEFORE = STAMMER_INJECTOR_RETIRED_AT - timedelta(hours=1)


@pytest.mark.parametrize("extra, given_back", [
    ({"completed_at": _AFTER}, 1),
    ({"completed_at": _BEFORE}, 3),
    ({"completed_at": _BEFORE, "audio_config": {"content_type": "news"}}, 1),
    ({"completed_at": _BEFORE, "audio_config": {"content_type": "storytelling"},
      "preferences": {"_story_engine": {"primary_engine": "comedy"}}}, 1),
], ids=["after-the-retirement", "before-it", "a-news-content-type", "a-comedy-story-engine"])
def test_the_census_judges_the_job_the_gate_judges(census, extra, given_back):
    """The census reads only its ``FIELDS``; a field the gate reads that it does not select makes the census judge a
    different job (a post-retirement job with every stammer given back), so its row must be the gate's on the whole
    doc."""
    doc = {**_job(script="", insertions=3, word_count_reference=17, transcript=_HEARD), **extra}
    doc["outputs"]["script"]["dialogue"] = _TURNS
    pron = doc["stages"]["job-audio"]["qa"]["pronunciation"]
    assert census.gate._delivery_insertions(doc, pron) == given_back
    assert census.judge(_selected(doc, census.FIELDS)) == census.judge(doc)
