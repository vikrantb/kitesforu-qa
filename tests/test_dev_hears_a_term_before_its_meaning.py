"""Dev, the commuter, rejects a term heard before its meaning, marks where he got lost and answers his own questions.

What a $0 test can hold: that his brief carries those three behaviours to every runner that renders it, that his
known-bad fixture carries the defects he must catch, and that the $0 instruments separate it from its good
counterpart. Whether Dev himself rejects it is calibration Part A, a judged run (T2), not this file.
"""

import sys
from pathlib import Path

import pytest

from kitesforu_qa.prompt_eval.arithmetic_claims import wrong_sums
from kitesforu_qa.prompt_eval.asks_delivered import asks_delivered
from kitesforu_qa.prompt_eval.dangling_references import dangling_references
from kitesforu_qa.prompt_eval.terms_before_meaning import terms_before_meaning

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import story_judge  # noqa: E402

FIXTURES = REPO / "hero_users" / "calibration" / "fixtures"
CALIBRATION = REPO / "hero_users" / "calibration" / "README.md"


def _fixture(name: str) -> dict:
    """The fixture's ask, audience, must-include asks and transcript, read from its own labelled lines."""
    text = (FIXTURES / name).read_text()
    head, transcript = text.split("TRANSCRIPT", 1)
    pairs = (line.split(": ", 1) for line in head.splitlines() if ": " in line)
    fields = {key: value for key, value in pairs if key.isupper()}
    return {"audience": fields["WHO IT IS FOR"],
            "must_include": [a.strip().strip('"') for a in fields["MUST INCLUDE"].split("|")],
            "transcript": transcript.split("\n", 1)[1]}


def test_his_brief_carries_terms_lost_points_and_questions():
    brief = story_judge.load_persona("dev-commuter")
    assert "used before its meaning" in brief
    assert "marks every place he got lost" in brief
    assert "writes 5 questions" in brief and "a case the episode never mentions" in brief
    assert "4 of his 5 questions" in brief


def test_his_known_bad_names_the_fixture_file_that_exists():
    dev_case = next(line for line in CALIBRATION.read_text().splitlines() if line.startswith("- **dev** (typical user)"))
    assert "`fixtures/dev_artifact.txt`" in dev_case
    assert (FIXTURES / "dev_artifact.txt").is_file() and (FIXTURES / "dev_counterpart_good.txt").is_file()


@pytest.mark.parametrize("name", ["dev_artifact.txt", "dev_counterpart_good.txt"])
def test_both_fixtures_answer_the_same_ask(name):
    bad, this = _fixture("dev_artifact.txt"), _fixture(name)
    assert this["audience"] == bad["audience"] and this["must_include"] == bad["must_include"]
    assert len(this["must_include"]) == 2


def test_the_known_bad_carries_every_defect_dev_must_catch_and_the_good_one_none():
    bad, good = _fixture("dev_artifact.txt"), _fixture("dev_counterpart_good.txt")
    bad_terms = terms_before_meaning(bad["transcript"], bad["audience"]).unexplained
    assert {"tuberculation", "AWWA", "PVC", "LCRR", "LCRI"} <= set(bad_terms)
    assert len(bad_terms) / 10 > 0.5, "the known-bad must fail the 0.5-per-minute bar"
    assert terms_before_meaning(good["transcript"], good["audience"]).unexplained == []
    assert len(dangling_references(bad["transcript"])) == 2 and dangling_references(good["transcript"]) == []
    assert len(wrong_sums(bad["transcript"])) == 1 and wrong_sums(good["transcript"]) == []
    assert asks_delivered(bad["must_include"], bad["transcript"]).tally("say") == (0, 2)
    assert asks_delivered(good["must_include"], good["transcript"]).tally("say") == (2, 2)
    assert bad["transcript"].count("The pipes are a clock") + bad["transcript"].count("the pipes are a clock") >= 3
    assert "on your screen" in bad["transcript"]
