"""A word the master voices letter by letter ("Mara" as "M-A-R-A", an all-caps "HAB" as "H-A-B") is a finding of its
own: under the spoken-not-written floors a short name spelled out is a few insertions, and no finding named it.
Synthetic text only."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from kitesforu_qa.spelled_words import spelled_words

_GATE = Path(__file__).resolve().parents[1] / "scripts" / "acceptance_gate.py"

TURNS = ["Then you should be serving them, not me.", "Tova.", "Ezra’s map.", "It is only paper, and you are tired.",
         "No.", "Then I will stay here with you."]
SPELLED = ("Then you should be serving them, not me. T-O-V-A. Ezras, M-A-P. It is only paper, and you are tired. N-O. "
           "Then I will stay here with you.")
CLEAN = ("Then you should be serving them, not me. Tova. Ezra's map. It is only paper, and you are tired. No. "
         "Then I will stay here with you.")


def test_each_word_voiced_letter_by_letter_is_named_in_the_order_heard():
    assert spelled_words(TURNS, SPELLED) == ["tova", "map", "no"]


def test_an_all_caps_readout_spelled_as_an_initialism_is_named():
    turns = ["Status board: HAB SEAL in two MIN.", "Move now."]
    assert spelled_words(turns, "Status board: H-A-B seal in two M-I-N. Move now.") == ["hab", "min"]


def test_words_spelled_back_to_back_are_each_named():
    """A readout's all-caps words, spelled with no break between them, and a letter that starts no word."""
    turns = ["Hatch HAB O2 at eleven.", "Eleven MIN SEAL NOW."]
    heard = "Hatch H-A-B-O 2 at eleven. Eleven M-I-N-S-E-A-L now."
    assert spelled_words(turns, heard) == ["hab", "min", "seal"]


def test_a_clean_take_names_nothing():
    assert spelled_words(TURNS, CLEAN) == []


def test_an_initialism_the_script_writes_and_the_recognizer_writes_whole_is_not_spelled_out():
    assert spelled_words(["The FBI agent called the U.S. office."], "The FBI agent called the U.S. office.") == []


def test_letters_that_spell_no_nearby_script_word_are_not_a_spelled_word():
    """The recognizer can write a stray run of letters; only a run that joins into the script word there counts."""
    assert spelled_words(["Tova waited by the door."], "Tova waited by the d o door.") == []
    assert spelled_words(["Tova waited. The map was old."], "Tova waited. The map was old. T-O-V-A.") == []
    # One letter is a word ("a", "I"), never a spelling: it takes two letters in a row.
    assert spelled_words(["It is a map."], "It a a map.") == []


@pytest.fixture(scope="module")
def gate():
    spec = importlib.util.spec_from_file_location("acceptance_gate_spelled", _GATE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _doc(heard: str, **pron) -> dict:
    turns = [{"speaker": "Owner" if k % 2 == 0 else "Cook", "text": t} for k, t in enumerate(TURNS)]
    return {"stages": {"job-audio": {"qa": {"pronunciation": {"enabled": True, "skipped": False, "insertions": 6,
                                                                "word_count_reference": 27, "transcript": heard,
                                                                **pron}}}},
            "outputs": {"script": {"dialogue": turns}}}


def test_the_gate_raises_one_major_naming_the_spelled_words(gate):
    issues = gate._spelled_word_issues(_doc(SPELLED))
    assert len(issues) == 1 and issues[0]["sev"] == "MAJOR"
    assert "'tova' (T-O-V-A)" in issues[0]["msg"] and "'no' (N-O)" in issues[0]["msg"]


def test_the_gate_is_silent_on_a_clean_take_and_a_skipped_check(gate):
    assert gate._spelled_word_issues(_doc(CLEAN)) == []
    assert gate._spelled_word_issues(_doc(SPELLED, skipped=True)) == []
    assert gate._spelled_word_issues(_doc(SPELLED, enabled=False)) == []
    assert gate._spelled_word_issues(_doc("")) == []


def test_both_grading_flows_run_the_check():
    """The video flow and the audio-only flow each run it beside the spoken-not-written check (both fetch the real
    artifact, so the pin reads the source)."""
    source = _GATE.read_text(encoding="utf-8")
    pair = "    issues.extend(_spoken_not_written_issues(d))\n    issues.extend(_spelled_word_issues(d))\n"
    assert source.count(pair) == 2
