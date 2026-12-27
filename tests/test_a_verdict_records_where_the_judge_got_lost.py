"""A typical user's verdict carries where they got lost and, when their persona asks, their own questions answered.

Hand-made: one row, two arms (old, new), one sample each, two verdict passes (the two orders).
Pass 1: old lost 3 times, answers 2 of 5; new lost once, answers 5 of 5.
Pass 2: old lost 1 time, answers 3 of 5; new lost 0 times, answers 4 of 5.
-> old: lost 2.0 per read, 5/10 answered | new: lost 0.5 per read, 9/10 answered.
"""

import pytest

from kitesforu_qa.prompt_eval.packets import ANSWER_SHAPE, INSTRUCTIONS, VERDICT
from kitesforu_qa.prompt_eval.unblind import AnswerError, build_report, render_report

LABELS = {"Script A": {"arm": "old", "sample": "1"}, "Script B": {"arm": "new", "sample": "1"}}
KEY = {"version": 1, "packets": {
    f"p000{i}": {"row": "row-1", "persona": "Dev", "role": "verdict", "family": family, "order": i - 1, "pair": "",
                 "labels": LABELS} for i, family in ((1, "openai"), (2, "google"))}}
QUESTIONS = ["q1", "q2", "q3", "q4", "q5"]


def answers(n_answered):
    return [f"answer {i}" if i < n_answered else None for i in range(5)]


def verdict(packet_id, old_lost, old_answered, new_lost, new_answered, questions=QUESTIONS):
    return {"packet_id": packet_id, "questions": questions, "ranking": ["Script B", "Script A"], "per_output": [
        {"label": "Script A", "keep_listening": False, "lost_at": [f"line {i}" for i in range(old_lost)],
         "answers": answers(old_answered)},
        {"label": "Script B", "keep_listening": True, "lost_at": [f"line {i}" for i in range(new_lost)],
         "answers": answers(new_answered)}]}


def test_lost_points_and_answered_questions_are_pooled_per_arm_with_their_n():
    report = build_report(KEY, [verdict("p0001", 3, 2, 1, 5), verdict("p0002", 1, 3, 0, 4)])
    arms = report["rows"]["row-1"]["arms"]
    assert (arms["old"]["lost_points_mean"], arms["old"]["lost_points_n"]) == (2.0, 2)
    assert arms["new"]["lost_points_mean"] == 0.5
    assert (arms["old"]["questions_answered"], arms["new"]["questions_answered"]) == ("5/10", "9/10")
    text = render_report(report)
    assert "lost points 2.00 per read (n=2)" in text and "questions answered 9/10" in text


def test_an_answer_without_either_field_still_unblinds_and_reports_neither():
    plain = {"packet_id": "p0001", "ranking": ["Script B", "Script A"],
             "per_output": [{"label": "Script A", "keep_listening": False}, {"label": "Script B", "keep_listening": True}]}
    arms = build_report(KEY, [plain])["rows"]["row-1"]["arms"]
    assert "lost_points_mean" not in arms["old"] and "questions_answered" not in arms["old"]


@pytest.mark.parametrize("broken", [
    lambda a: a["per_output"][0].update(answers=["only one"]),     # one answer for five questions
    lambda a: a["per_output"][0].update(lost_at="line 3"),          # not a list
    lambda a: a.update(questions="q1"),                             # not a list
])
def test_a_malformed_listening_record_is_refused_not_dropped(broken):
    answer = verdict("p0001", 1, 1, 0, 5)
    broken(answer)
    with pytest.raises(AnswerError):
        build_report(KEY, [answer])


def test_the_judge_is_asked_for_both_in_the_packet():
    shape = ANSWER_SHAPE[VERDICT]
    assert "questions" in shape and {"lost_at", "answers"} <= set(shape["per_output"][0])
    assert "where you got lost" in INSTRUCTIONS[VERDICT] and "persona file asks you to write questions" in \
        INSTRUCTIONS[VERDICT]
