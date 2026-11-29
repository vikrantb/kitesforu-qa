"""Unblinding turns judge answers into mean rank, keep-listening rate and the noise band, with the n beside each.

A hand-made example: one row, three arms (x, y, z) with two samples each, so six outputs per packet and a
normalised rank of position / 5. Two verdict passes (the two orders) and one expert pass.

Pass A ranks  x1 y1 x2 z1 y2 z2  -> x1 0.0  y1 0.2  x2 0.4  z1 0.6  y2 0.8  z2 1.0
Pass B ranks  x2 x1 y1 y2 z2 z1  -> x2 0.0  x1 0.2  y1 0.4  y2 0.6  z2 0.8  z1 1.0
Mean rank:    x (0 + .4 + 0 + .2)/4 = .15   y (.2 + .8 + .4 + .6)/4 = .5   z (.6 + 1 + .8 + 1)/4 = .85
Sample means: x1 .1  x2 .2 (spread .1) | y1 .3  y2 .7 (spread .4) | z1 .8  z2 .9 (spread .1) -> band .4
Keep:         x 4/4 | y1 2/2, y2 1/2 -> 3/4, spread .5 | z 0/4 -> keep band .5
"""

import pytest

from kitesforu_qa.prompt_eval.packets import ANSWER_SHAPE, VERDICT
from kitesforu_qa.prompt_eval.unblind import AnswerError, build_report, render_report

LABELS = {"Script A": ("x", "1"), "Script B": ("x", "2"), "Script C": ("y", "1"),
          "Script D": ("y", "2"), "Script E": ("z", "1"), "Script F": ("z", "2")}
NAME = {v: k for k, v in LABELS.items()}


def entry(role, family, order, persona="Dev"):
    return {"row": "row-1", "persona": persona, "role": role, "family": family, "order": order, "pair": "",
            "labels": {label: {"arm": arm, "sample": sample} for label, (arm, sample) in LABELS.items()}}


KEY = {"version": 1, "packets": {
    "p0001": entry("verdict", "openai", 0),
    "p0002": entry("verdict", "google", 1),
    "p0003": entry("defects", "openai", 0, persona="Marcus"),
    "p0004": entry("defects", "openai", 1, persona="Marcus"),
}}


def verdict(packet_id, order, kept):
    ranking = [NAME[(o[0], o[1])] for o in order]
    return {"packet_id": packet_id, "ranking": ranking,
            "per_output": [{"label": NAME[(o[0], o[1])], "keep_listening": (o[0], o[1]) in kept, "defects": []}
                           for o in order]}


PASS_A = verdict("p0001", ["x1", "y1", "x2", "z1", "y2", "z2"], kept={("x", "1"), ("y", "1"), ("x", "2")})
PASS_B = verdict("p0002", ["x2", "x1", "y1", "y2", "z2", "z1"],
                 kept={("x", "2"), ("x", "1"), ("y", "1"), ("y", "2")})
# An expert who ranks and votes anyway, the opposite way to the typical users: neither may move the score.
EXPERT = {"packet_id": "p0003", "ranking": list(reversed(PASS_A["ranking"])), "per_output": [
    {"label": label, "keep_listening": arm == "z", "defects": ["invents a statistic"] if arm == "z" else []}
    for label, (arm, _) in LABELS.items()]}


@pytest.fixture
def report():
    return build_report(KEY, [PASS_A, PASS_B, EXPERT])


def test_mean_rank_and_keep_listening_per_arm(report):
    arms = report["rows"]["row-1"]["arms"]
    assert {a: s["mean_rank"] for a, s in arms.items()} == {"x": 0.15, "y": 0.5, "z": 0.85}
    assert {a: s["keep_listening"] for a, s in arms.items()} == {"x": "4/4", "y": "3/4", "z": "0/4"}
    assert {a: s["keep_listening_rate"] for a, s in arms.items()} == {"x": 1.0, "y": 0.75, "z": 0.0}
    assert {a: s["n"] for a, s in arms.items()} == {"x": 4, "y": 4, "z": 4}


def test_the_noise_band_is_the_largest_spread_between_two_samples_of_one_arm(report):
    band = report["rows"]["row-1"]["noise_band"]
    assert {a: s["mean_rank_spread"] for a, s in band["per_arm"].items()} == {"x": 0.1, "y": 0.4, "z": 0.1}
    assert band["mean_rank"] == 0.4
    assert {a: s["keep_listening_spread"] for a, s in band["per_arm"].items()} == {"x": 0.0, "y": 0.5, "z": 0.0}
    assert band["keep_listening_rate"] == 0.5
    assert band["per_arm"]["y"]["samples"]["2"] == {"mean_rank": 0.7, "keep_listening_rate": 0.5,
                                                    "keep_listening": "1/2", "n": 2}


def test_an_arm_with_one_sample_has_no_band():
    key = {"packets": {"p1": {**entry("verdict", "openai", 0), "labels": {
        "Script A": {"arm": "x", "sample": "1"}, "Script B": {"arm": "y", "sample": "1"}}}}}
    answer = {"packet_id": "p1", "ranking": ["Script B", "Script A"],
              "per_output": [{"label": "Script A", "keep_listening": True},
                             {"label": "Script B", "keep_listening": True}]}
    band = build_report(key, [answer])["rows"]["row-1"]["noise_band"]
    assert band["mean_rank"] is None and band["per_arm"]["x"]["mean_rank_spread"] is None
    assert "none (no arm has 2 samples)" in render_report(build_report(key, [answer]))


def test_experts_report_defects_and_never_move_the_rank(report):
    assert report["n"] == {"packets": 4, "answered": 3, "unanswered": 1, "verdict_answers": 2, "defect_answers": 1,
                           "verdict_judgements": 12}
    assert report["unanswered_packets"] == ["p0004"]
    defects = report["rows"]["row-1"]["defects"]
    assert set(defects) == {"z"} and len(defects["z"]) == 2
    assert {d["persona"] for d in defects["z"]} == {"Marcus"}
    assert report["rows"]["row-1"]["verdict_answers"] == 2


def test_the_pooled_score_splits_by_judge_family(report):
    x = report["arms"]["x"]
    assert x["mean_rank"] == 0.15 and x["n"] == 4
    assert x["by_family"] == {"google": {"mean_rank": 0.1, "keep_listening_rate": 1.0, "keep_listening": "2/2", "n": 2},
                              "openai": {"mean_rank": 0.2, "keep_listening_rate": 1.0, "keep_listening": "2/2", "n": 2}}


def test_every_line_of_the_text_report_carries_its_n(report):
    text = render_report(report)
    score_lines = [line for line in text.splitlines() if "mean rank 0" in line or "mean rank 1" in line]
    assert len(score_lines) == 6, text
    assert all("n=" in line for line in score_lines)
    assert "verdict answers n=2" in text and "noise band: rank 0.400, keep 0.500" in text


@pytest.mark.parametrize("broken, refusal", [
    ({**PASS_A, "ranking": PASS_A["ranking"][:-1]}, "ranking must list every label"),
    ({**PASS_A, "ranking": PASS_A["ranking"][:-1] + PASS_A["ranking"][:1]}, "ranking must list every label"),
    ({**PASS_A, "per_output": PASS_A["per_output"][:-1]}, "cover each label once"),
    ({**PASS_A, "per_output": [{**o, "keep_listening": "yes"} for o in PASS_A["per_output"]]}, "true or false"),
    ({**PASS_A, "packet_id": "p9999"}, "not a packet of this run"),
], ids=["label-missing", "label-twice", "per-output-missing", "keep-not-bool", "unknown-packet"])
def test_a_malformed_answer_is_refused_not_dropped(broken, refusal):
    with pytest.raises(AnswerError, match=refusal):
        build_report(KEY, [broken, PASS_B])


def test_a_packet_answered_twice_is_refused():
    with pytest.raises(AnswerError, match="answered twice"):
        build_report(KEY, [PASS_A, PASS_A])


def test_every_keep_listening_word_the_answer_shape_shows_is_unblinded():
    """A judge that answers in the words the shape shows is scored, not refused: one refused answer refuses the run."""
    shown = ANSWER_SHAPE[VERDICT]["per_output"][0]["keep_listening"].split(" or ")
    assert shown == ["true", "false"]
    for word in shown + [w.upper() for w in shown]:
        answer = {**PASS_A, "per_output": [{**o, "keep_listening": word} for o in PASS_A["per_output"]]}
        x = build_report(KEY, [answer, PASS_B])["rows"]["row-1"]["arms"]["x"]
        assert x["keep_listening"] == ("4/4" if word.lower() == "true" else "2/4"), word
