"""A reviewer earns trust by choosing what real people chose, never by agreeing with another model."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import reviewer_agreement as ra  # noqa: E402

PEOPLE = [{"preferred": f"good-{i}", "over": f"bad-{i}", "who": "viewers"} for i in range(ra.ENOUGH_PAIRS)]


def _reviews(name, good, bad):
    return [{"reviewer": name, "piece": f"{kind}-{i}", "score": s}
            for i in range(ra.ENOUGH_PAIRS) for kind, s in (("good", good), ("bad", bad))]


def test_the_reviewer_who_chooses_like_people_is_told_apart_from_the_one_who_does_not():
    out = ra.report(PEOPLE, _reviews("like-people", 4, 2) + _reviews("backwards", 2, 4))
    assert out["like-people"]["verdict"] == "chooses like people" and out["like-people"]["share"] == 1.0
    assert out["backwards"]["verdict"] == "does not choose like people"
    assert out["backwards"]["disagreed"][0] == "bad-0 over good-0"


def test_scoring_everything_alike_is_not_agreement():
    r = ra.report(PEOPLE, _reviews("flat", 3, 3))["flat"]
    assert r["agreed"] == 0 and r["tied"] == ra.ENOUGH_PAIRS and r["verdict"] == "does not choose like people"


def test_a_handful_of_pairs_is_never_called_trust():
    r = ra.report(PEOPLE[:-1], _reviews("lucky", 5, 1))["lucky"]
    assert r["share"] == 1.0 and r["verdict"] == "too few pairs to say"


def test_a_piece_it_never_scored_is_counted_not_guessed():
    r = ra.report(PEOPLE, _reviews("partial", 5, 1)[:4])["partial"]
    assert (r["pairs"], r["not_scored"]) == (2, ra.ENOUGH_PAIRS - 2)


@pytest.mark.parametrize("who", ["", "an AI viewer", "gemini", "the persona panel", "ChatGPT", "GPT4o", "Sonnet",
                                 "Opus", "the personas", "sofia-creator", "tess-feed-scroller"])
def test_a_models_opinion_is_refused_as_human_evidence(who):
    with pytest.raises(ra.EvidenceError, match="who"):
        ra.human_pairs([{"preferred": "a", "over": "b", "who": who}])


@pytest.mark.parametrize("who", ["founder", "viewers", "a film critic", "an estate agent", "a judge", "a fashion model"])
def test_a_person_is_accepted_whatever_their_job(who):
    assert ra.human_pairs([{"preferred": "a", "over": "b", "who": who}]) == [("a", "b")]


@pytest.mark.parametrize("right,verdict", [(6, "chooses like people"), (5, "does not choose like people")])
def test_trust_starts_at_three_pairs_in_four(right, verdict):
    rows = [r for i in range(8) for r in (
        {"reviewer": "x", "piece": f"good-{i}", "score": 4 if i < right else 1},
        {"reviewer": "x", "piece": f"bad-{i}", "score": 2})]
    people = [{"preferred": f"good-{i}", "over": f"bad-{i}", "who": "viewers"} for i in range(8)]
    assert ra.report(people, rows)["x"]["verdict"] == verdict


def test_a_piece_scored_twice_counts_as_its_mean():
    rows = [{"reviewer": "x", "piece": "a", "score": s} for s in (5, 1)]
    assert ra.mean_scores(rows) == {"x": {"a": 3.0}}


@pytest.mark.parametrize("score", [None, "4", True, float("nan"), float("inf")])
def test_a_score_that_is_no_number_is_refused(score):
    with pytest.raises(ra.EvidenceError, match="number"):
        ra.mean_scores([{"reviewer": "x", "piece": "a", "score": score}])


def test_people_who_chose_both_ways_settle_nothing():
    with pytest.raises(ra.EvidenceError, match="both ways"):
        ra.human_pairs([{"preferred": "a", "over": "b", "who": "founder"},
                        {"preferred": "b", "over": "a", "who": "viewers"}])


def test_the_command_says_when_it_has_no_human_evidence(tmp_path, capsys):
    (tmp_path / "p.json").write_text("[]")
    (tmp_path / "r.json").write_text(json.dumps(_reviews("x", 1, 2)))
    assert ra.main(["--people", str(tmp_path / "p.json"), "--reviews", str(tmp_path / "r.json")]) == 2
    assert "no human pairs" in capsys.readouterr().err
