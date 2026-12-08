"""A restating turn has one written definition, and every labeller's labels are read against it the same way.

The definition (``prompt_eval/restatement.py``'s docstring): a turn restates when its main point was already made
earlier in the piece; a first statement never does; new teaching that serves the thesis does not; a half-new turn is
half; the single close and the spoken asks are reported apart. The synthetic controls are this repo's own (it is
public); real scripts and their hand labels stay in the private fixtures directory.
"""

import json

import pytest

from kitesforu_qa.prompt_eval import restatement_controls as controls
from kitesforu_qa.prompt_eval.fixtures import FixtureError, Output
from kitesforu_qa.prompt_eval.hand_labels import read_hand_label
from kitesforu_qa.prompt_eval.packets import INSTRUCTIONS, RESTATEMENT
from kitesforu_qa.prompt_eval.restatement import (
    DEFINITION,
    LABELS,
    TurnLabelError,
    numbered_turns,
    read_turn_labels,
    restating_share,
)


def turn(number, label="new", earlier=(), why="a reason"):
    return {"turn": number, "label": label, "earlier": list(earlier), "why": why}


def test_a_first_statement_never_restates():
    for label in ("restates", "half"):
        with pytest.raises(TurnLabelError, match="turn 1 is a first statement"):
            read_turn_labels([turn(1, label), turn(2)], 2)
        with pytest.raises(TurnLabelError, match="earlier must list turns before it"):
            read_turn_labels([turn(1, label, [2]), turn(2)], 2)
    # Positive control: the same label on a later turn that names the turn it repeats is read.
    labels = read_turn_labels([turn(1), turn(2, "restates", [1])], 2)
    assert [t.label for t in labels] == ["new", "restates"] and labels[1].earlier == (1,)


def test_a_restating_turn_names_an_earlier_turn_never_itself_or_a_later_one():
    with pytest.raises(TurnLabelError, match="names no earlier turn"):
        read_turn_labels([turn(1), turn(2, "restates")], 2)
    with pytest.raises(TurnLabelError, match="names no earlier turn"):
        read_turn_labels([turn(1), turn(2, "half")], 2)
    for earlier in ([2], [3], [0], ["two"]):
        with pytest.raises(TurnLabelError, match="earlier must list turns before it"):
            read_turn_labels([turn(1), turn(2, "restates", earlier), turn(3)], 3)


def test_every_turn_is_labelled_once_with_a_known_label_and_a_reason():
    with pytest.raises(TurnLabelError, match=r"turns \[2\] have no label"):
        read_turn_labels([turn(1)], 2)
    with pytest.raises(TurnLabelError, match="turn 1 is labelled twice"):
        read_turn_labels([turn(1), turn(1), turn(2)], 2)
    with pytest.raises(TurnLabelError, match="not a turn number from 1 to 2"):
        read_turn_labels([turn(1), turn(2), turn(3)], 2)
    with pytest.raises(TurnLabelError, match="is not one of"):
        read_turn_labels([turn(1), turn(2, "summary")], 2)
    with pytest.raises(TurnLabelError, match="why must be a one-line reason"):
        read_turn_labels([turn(1), turn(2, why=" ")], 2)
    with pytest.raises(TurnLabelError, match="must be a list of objects"):
        read_turn_labels({"1": "new"}, 1)
    labels = read_turn_labels([{"turn": "2", "label": "Restates", "earlier": ["1"], "why": "r"}, turn(1)], 2)
    assert [(t.turn, t.label, t.earlier) for t in labels] == [(1, "new", ()), (2, "restates", (1,))]


def test_the_single_close_is_one_passage():
    with pytest.raises(TurnLabelError, match="the close is one passage"):
        read_turn_labels([turn(1), turn(2, "close"), turn(3), turn(4, "close")], 4)
    labels = read_turn_labels([turn(1), turn(2), turn(3, "close"), turn(4, "close")], 4)
    assert [t.label for t in labels] == ["new", "new", "close", "close"]


def test_the_share_counts_restating_words_and_reports_half_close_and_asks_apart():
    share = restating_share([10, 20, 30, 15, 25], ["new", "restates", "half", "close", "ask"])
    assert (share.words, share.restating, share.half, share.close, share.ask) == (100, 20, 30, 15, 25)
    assert share.restating_share == 0.2 and share.with_half_share == 0.5
    assert share.close_share == 0.15 and share.ask_share == 0.25
    with pytest.raises(TurnLabelError):
        restating_share([10, 20], ["new"])


def test_a_turn_is_a_line_a_paragraph_or_a_one_paragraph_texts_sentence():
    dialogue = Output("a", "r", "1", lines=(("Host1", "One. Two."), ("Host2", "Three.")))
    assert [(t.number, t.speaker, t.text) for t in numbered_turns(dialogue)] == [
        (1, "Host1", "One. Two."), (2, "Host2", "Three.")]
    paragraphs = Output("a", "r", "1", text="First line\nwrapped here. Still one.\n \r\nSecond para.\n\nThird.")
    assert [t.text for t in numbered_turns(paragraphs)] == ["First line wrapped here. Still one.", "Second para.",
                                                             "Third."]
    transcript = Output("a", "r", "1", text="A coin sinks. Steel sinks too!\nWhy? Shape.")
    assert [t.text for t in numbered_turns(transcript)] == ["A coin sinks.", "Steel sinks too!", "Why?", "Shape."]
    assert [t.words for t in numbered_turns(transcript)] == [3, 3, 1, 1]


def test_the_definition_is_the_module_docstring_and_every_restatement_packet_carries_it():
    assert DEFINITION.startswith("Restatement, defined once: a turn restates when its main point was already made")
    for label in LABELS:
        assert label.upper() in DEFINITION, f"the definition never defines {label!r}"
    for rule in ("A first statement never restates", "New teaching that serves the thesis does not restate",
                 "is HALF", "The single close is reported apart", "The spoken asks are reported apart"):
        assert rule in DEFINITION
    assert INSTRUCTIONS[RESTATEMENT].endswith(DEFINITION)


def control_share(arm):
    (output,) = [o for o in controls.control_outputs() if o.arm == arm]
    turns = numbered_turns(output)
    return turns, restating_share([t.words for t in turns], [t.label for t in controls.hand_labels(arm)])


def test_the_two_controls_share_a_topic_and_a_length_and_the_restated_one_restates_about_40_percent():
    restated_turns, restated = control_share(controls.RESTATED_ARM)
    all_new_turns, all_new = control_share(controls.ALL_NEW_ARM)
    assert len(restated_turns) == len(all_new_turns) == 10
    assert 380 <= restated.words <= 430 and 380 <= all_new.words <= 430
    assert 0.35 <= restated.restating_share <= 0.45
    assert all_new.restating_share == 0.0 and all_new.with_half_share == 0.0
    assert restated.restating_share > all_new.restating_share
    assert [t.label for t in controls.hand_labels(controls.ALL_NEW_ARM)] == ["new"] * 10
    first = controls.hand_labels(controls.RESTATED_ARM)[0]
    assert first.label == "new" and "first statement" in first.why
    # The hand labels obey the definition they illustrate: the one reader accepts them as written.
    for arm in controls.ARMS:
        labels = controls.hand_labels(arm)
        raw = [{"turn": t.turn, "label": t.label, "earlier": list(t.earlier), "why": t.why} for t in labels]
        assert read_turn_labels(raw, len(labels)) == labels


def write_hand_label(root, output, turns):
    path = root / output.arm / output.row_id / f"{output.sample}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"turns": turns}))
    return path


def test_a_hand_label_is_read_only_while_it_still_fits_the_outputs_turns(tmp_path):
    output = Output("arm-x", "row-y", "1", lines=(("Narrator", "Bread rises because of gas."),
                                                   ("Narrator", "Again, it is the gas.")))
    turns = numbered_turns(output)
    assert read_hand_label(tmp_path, output, turns) is None
    good = [{"turn": 1, "starts": "Bread rises", "label": "new", "why": "first statement"},
            {"turn": 2, "starts": "Again, it", "label": "restates", "earlier": [1], "why": "turn 1 again"}]
    write_hand_label(tmp_path, output, good)
    assert [t.label for t in read_hand_label(tmp_path, output, turns)] == ["new", "restates"]
    drifted = [dict(good[0]), dict(good[1], starts="Yeast eats sugar")]
    path = write_hand_label(tmp_path, output, drifted)
    with pytest.raises(FixtureError, match="other turns than this output's"):
        read_hand_label(tmp_path, output, turns)
    write_hand_label(tmp_path, output, [dict(good[0], label="restates"), good[1]])
    with pytest.raises(FixtureError, match=f"{path.name}: .*turn 1 is a first statement"):
        read_hand_label(tmp_path, output, turns)
