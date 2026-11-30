"""The spoken-not-written check gives back the producer's own delivery, and nothing else.

The producer can voice a fiction line with a stammer injected on its first word, and directs laughs and sighs that a
recognizer writes as "heh". Its pronunciation check scores those as insertions against the script, so a master with no
invented word could cross both floors. A word the master really adds, a voice looping a word, and a name spelled letter
by letter still count. Synthetic text only; the producer's counts are literals, and the last test re-derives them with
the producer's own code.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from producer_tree import workers_python

from kitesforu_qa.delivery_insertions import delivery_insertions

_GATE = Path(__file__).resolve().parents[1] / "scripts" / "acceptance_gate.py"

TURNS = [{"speaker": "Cook", "text": "It’s not the oven I worry about. It’s the hour after service."},
         {"speaker": "Owner", "text": "Then close early with me before the rain gets worse."},
         {"speaker": "Cook", "text": "I’m still needed here, whatever the bookings say."},
         {"speaker": "Owner", "text": "But nobody is booked, and the soup will not sell itself."},
         {"speaker": "Cook", "text": "You always said the kitchen was the last room to go dark."}]
CLEAN = ("It's not the oven I worry about. It's the hour after service. Then close early with me before the rain gets "
         "worse. I'm still needed here, whatever the bookings say. But nobody is booked, and the soup will not sell "
         "itself. You always said the kitchen was the last room to go dark.")
#: Four line openings stammered and two laughs heard as "heh": 6 insertions against 53 words, no word invented.
DELIVERED = (CLEAN.replace("It's not", "Heh, it's, it's not").replace("Then close", "Then, then close")
             .replace("I'm still", "I'm, I'm still").replace("But nobody", "Heh, but, but nobody"))
#: The same delivery plus a clause nobody wrote: 15 insertions.
DELIVERED_AND_INVENTED = DELIVERED.replace(
    "sell itself.", "sell itself, and the landlord knows that better than anyone here.")
#: A voice that says "the" seven times: 6 insertions, one run.
LOOPED = CLEAN.replace("before the rain", "before the the the the the the the rain")
SPELLED_TURNS = [{"speaker": "Owner", "text": "Then you should be serving them, not me."},
                 {"speaker": "Owner", "text": "Tova."}, {"speaker": "Cook", "text": "Ezra’s map."},
                 {"speaker": "Owner", "text": "It is only paper, and you are tired."}, {"speaker": "Cook", "text": "No."},
                 {"speaker": "Owner", "text": "Then I will stay here with you."}]
#: Short capitalised words read as initialisms: 6 insertions against 27 words, every one a letter.
SPELLED = ("Then you should be serving them, not me. T-O-V-A. Ezras, M-A-P. It is only paper, and you are tired. N-O. "
           "Then I will stay here with you.")

#: ``(turns, heard) -> (insertions, words in the reference)``, as the producer's ``compute_wer`` scores
#: ``spoken_reference(turns)`` against ``heard``.
PRODUCER_COUNTS = {"delivered": (TURNS, DELIVERED, 6, 53), "invented": (TURNS, DELIVERED_AND_INVENTED, 15, 53),
                   "looped": (TURNS, LOOPED, 6, 53), "spelled": (SPELLED_TURNS, SPELLED, 6, 27)}


@pytest.fixture(scope="module")
def gate():
    spec = importlib.util.spec_from_file_location("acceptance_gate_delivery", _GATE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _doc(name: str) -> dict:
    turns, heard, inserted, reference = PRODUCER_COUNTS[name]
    pron = {"enabled": True, "skipped": False, "insertions": inserted, "word_count_reference": reference,
            "transcript": heard}
    return {"stages": {"job-audio": {"qa": {"pronunciation": pron}}}, "outputs": {"script": {"dialogue": turns}}}


def _script(turns: list[dict]) -> str:
    return "\n".join(t["text"] for t in turns)


def test_a_master_whose_only_extras_are_the_producers_delivery_is_not_a_finding(gate):
    assert delivery_insertions(_script(TURNS), DELIVERED) == 6
    assert gate._spoken_not_written_issues(_doc("delivered")) == []


def test_an_invented_clause_beside_the_delivery_is_still_a_major(gate):
    issues = gate._spoken_not_written_issues(_doc("invented"))
    assert [i["sev"] for i in issues] == ["MAJOR"]
    assert "the master says 9 words its script does not" in issues[0]["msg"]
    assert "6 more were the producer's own stammers and vocalised laughs or sighs" in issues[0]["msg"]


def test_a_name_spelled_letter_by_letter_is_still_a_major(gate):
    assert delivery_insertions(_script(SPELLED_TURNS), SPELLED) == 0
    assert [i["sev"] for i in gate._spoken_not_written_issues(_doc("spelled"))] == ["MAJOR"]


def test_a_looping_voice_gets_back_one_repeat_and_is_still_a_major(gate):
    assert delivery_insertions(_script(TURNS), LOOPED) == 1
    assert [i["sev"] for i in gate._spoken_not_written_issues(_doc("looped"))] == ["MAJOR"]


def test_a_repeat_the_script_wrote_is_not_given_back():
    assert delivery_insertions("You’re— you’re always half lit.", "You're, you're always half lit.") == 0
    assert delivery_insertions("Oh, ha, I see.", "Oh, ha, I see.") == 0


def test_no_stretch_gives_back_more_than_it_inserted():
    assert delivery_insertions("um hmm", "um hmm") == 0
    assert delivery_insertions("Well then.", "Well, um, then.") == 1


@pytest.fixture(scope="module")
def producer(workers_src) -> dict:
    py = workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
    probe = r'''
import json, sys, warnings
sys.path.insert(0, sys.argv[1])
warnings.simplefilter("ignore")
from workers.stages.audio.quality.pronunciation import compute_wer, spoken_reference
cases = json.loads(sys.stdin.read())
print(json.dumps({k: [compute_wer(spoken_reference(t), h)[f] for f in ("insertions", "n_ref")] for k, (t, h) in cases.items()}))
'''
    cases = {name: [turns, heard] for name, (turns, heard, _, _) in PRODUCER_COUNTS.items()}
    run = subprocess.run([py, "-I", "-c", probe, workers_src], input=json.dumps(cases), capture_output=True,
                         text=True, timeout=180)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("name", sorted(PRODUCER_COUNTS))
def test_the_fixtures_carry_the_producers_counts(producer, name):
    assert producer[name] == list(PRODUCER_COUNTS[name][2:]), name
