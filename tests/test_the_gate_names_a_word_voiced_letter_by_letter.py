"""A word the master voices letter by letter ("Mara" as "M-A-R-A", an all-caps "ZUL" as "Z-U-L") is a finding of its
own: under the spoken-not-written floors a short name spelled out is a few insertions, and no finding named it. A word
whose reading IS its letters is not that defect: one the script writes as letters (A/B, I/O, U.S.) is not named, and
an all-caps token the producer's acronym pass spells (BFS) is a MINOR. Synthetic text only: every name, readout and
token here is invented."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from producer_tree import workers_python

from kitesforu_qa import spelled_words as mirror
from kitesforu_qa.spelled_words import SAID_AS_WORDS, letter_readings, spelled_words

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
    turns = ["Status board: ZUL PRAX in two VEK.", "Move now."]
    assert spelled_words(turns, "Status board: Z-U-L prax in two V-E-K. Move now.") == ["zul", "vek"]


def test_words_spelled_back_to_back_are_each_named():
    """A readout's all-caps words, spelled with no break between them, and a letter that starts no word."""
    turns = ["Open the ZUL K9 bay at noon.", "Noon VEK PRAX GO."]
    heard = "Open the Z-U-L-K 9 bay at noon. Noon V-E-K-P-R-A-X go."
    assert spelled_words(turns, heard) == ["zul", "vek", "prax"]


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


def test_a_word_whose_reading_is_its_letters_is_known_from_how_the_script_writes_it():
    turns = ["Run one A/B test per post.", "The I/O board failed.", "She flew to the U.S. office.",
             "Use BFS on the graph.", "Ask JK about the PRAX readout.", "NASA said NOW, not WHERE.", "Mara waited."]
    assert letter_readings(turns) == {"ab": "letters", "io": "letters", "us": "letters", "bfs": "caps", "jk": "caps",
                                      "prax": "caps"}


def test_an_everyday_word_after_a_determiner_with_a_word_after_it_reads_as_letters():
    """The producer spells CAN, DID, DO, NO and RAN where they name a thing: a determiner before, a word after."""
    assert letter_readings(["Check the CAN bus wiring today."]) == {"can": "caps"}
    assert letter_readings(["Your NO levels rise.", "She is an MD or a DO here."]) == {"no": "caps", "md": "caps",
                                                                                         "do": "caps"}
    assert letter_readings(["We CAN fix it.", "You DO need it.", "It was the CAN.", "The CAN-do crew"]) == {}


def _one_turn_doc(text: str, heard: str) -> dict:
    return {"stages": {"job-audio": {"qa": {"pronunciation": {"enabled": True, "skipped": False, "insertions": 2,
                                                                "word_count_reference": 9, "transcript": heard}}}},
            "outputs": {"script": {"dialogue": [{"speaker": "Owner", "text": text}]}}}


@pytest.mark.parametrize("text, heard", [
    ("Run one A/B test per post and keep the winner.", "Run one A B test per post and keep the winner."),
    ("The I/O board failed again.", "The I O board failed again."),
    ("She flew to the U.S. office today.", "She flew to the U S office today."),
], ids=["a-slash-b", "i-slash-o", "dotted-us"])
def test_letters_the_script_writes_read_as_letters_are_not_named(gate, text, heard):
    assert spelled_words([text], heard), "the probe must see the letters, or the case proves nothing"
    assert gate._spelled_word_issues(_one_turn_doc(text, heard)) == []


def test_an_all_caps_token_the_producer_spells_is_a_minor_not_a_major(gate):
    issues = gate._spelled_word_issues(_one_turn_doc("Use BFS on the graph, then JK checks it.",
                                                     "Use B F S on the graph, then J K checks it."))
    assert [i["sev"] for i in issues] == ["MINOR"]
    assert "'bfs' (B-F-S)" in issues[0]["msg"] and "'jk' (J-K)" in issues[0]["msg"]


@pytest.mark.parametrize("text, heard, sev", [
    ("Check the CAN bus wiring today.", "Check the C A N bus wiring today.", "MINOR"),
    ("Your NO levels rise again.", "Your N O levels rise again.", "MINOR"),
    ("We CAN fix it today.", "We C A N fix it today.", "MAJOR"),
], ids=["the-can-bus", "your-no-levels", "we-can-fix-it"])
def test_an_everyday_word_is_a_minor_only_where_the_producer_spells_it(gate, text, heard, sev):
    assert [i["sev"] for i in gate._spelled_word_issues(_one_turn_doc(text, heard))] == [sev]


def test_a_name_or_a_word_the_producer_says_whole_is_still_a_major_beside_an_initialism(gate):
    issues = gate._spelled_word_issues(_one_turn_doc("Mara read the BFS plan to NASA.",
                                                     "M-A-R-A read the B F S plan to N-A-S-A."))
    assert sorted(i["sev"] for i in issues) == ["MAJOR", "MINOR"]
    major = next(i for i in issues if i["sev"] == "MAJOR")
    assert "'mara' (M-A-R-A)" in major["msg"] and "'nasa' (N-A-S-A)" in major["msg"] and "bfs" not in major["msg"]


#: The sentences each token is read in, by the producer and by the mirror: the word before and after decides some.
CONTEXTS = {
    "neutral": "we saw {} there",
    "after-a-determiner": "check the {} today",
    "after-a-possessive": "your {} levels rise",
    "after-a-subject": "you {} need it",
    "a-determiner-then-a-stop": "it was the {}.",
}


def test_the_words_said_whole_are_the_producers(workers_src):
    """``SAID_AS_WORDS`` mirrors the producer's acronym pass: its say-as-word and emphasis lists, plus the five tokens
    it leaves alone. In every context, the producer's own ``transform_acronym_spell_out`` spells a token exactly when
    ``letter_readings`` reads it as caps: an unknown one everywhere, an everyday one it spells after a determiner
    only there."""
    py = workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
    probe = r'''
import json, sys, warnings
sys.path.insert(0, sys.argv[1])
warnings.simplefilter("ignore")
from workers.stages.audio import everyday_words as e, script_normalizer as n
asked = json.loads(sys.stdin.read())
ctx = n.NormalizationContext()
spelled = {name: [t for t in asked["tokens"] if ".".join(t) + "." in n.transform_acronym_spell_out(form.format(t), ctx)[0]]
           for name, form in asked["contexts"].items()}
print(json.dumps({"lists": sorted(set(n.DEFAULT_ACRONYMS_AS_WORDS) | set(n.EMPHASIS_CAPS_WORDS)), "spelled": spelled,
                  "determiners": sorted(e.DETERMINERS), "after_a_determiner": sorted(e.ABBREVIATIONS_AFTER_A_DETERMINER)}))
'''
    tokens = sorted(SAID_AS_WORDS | {"BFS", "ZUL", "ACT", "ADD", "HAD", "MAP"})
    run = subprocess.run([py, "-I", "-c", probe, workers_src], input=json.dumps({"tokens": tokens, "contexts": CONTEXTS}),
                         capture_output=True, text=True, timeout=180)
    assert run.returncode == 0, run.stderr[-2000:]
    got = json.loads(run.stdout.strip().splitlines()[-1])
    assert set(got["lists"]) <= SAID_AS_WORDS
    # The contexts exercise two determiners; the copied sets are compared whole, so a drifted copy fails here.
    assert set(got["determiners"]) == mirror._DETERMINERS
    assert set(got["after_a_determiner"]) == mirror._SPELLED_AFTER_A_DETERMINER
    assert {t for t in got["spelled"]["after-a-determiner"] if t in SAID_AS_WORDS}, \
        "no everyday word is spelled after a determiner: the matrix never reaches that rule, so it proves nothing there"
    mismatches = [(name, t) for name, form in CONTEXTS.items() for t in tokens
                  if (t in got["spelled"][name]) != (letter_readings([form.format(t)]).get(t.lower()) == "caps")]
    assert mismatches == [], mismatches
