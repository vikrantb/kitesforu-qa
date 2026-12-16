"""The spoken-not-written check gives back the stammers and laughs or sighs the producer injects, and nothing else.

The producer can voice a fiction line with a stammer on its opening word, and directs laughs and sighs that a
recognizer writes as "heh". Its pronunciation check scores those as insertions against the script, so a master with no
invented word could cross both floors. A word the master really adds, a doubled word anywhere but a turn's opening, a
hesitation, and a name spelled letter by letter still count. Each guard has a test that fails without it. Synthetic text only; the producer's counts are literals, and the last test re-derives them with
the producer's own code.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from producer_tree import workers_python

from kitesforu_qa.delivery_insertions import (STAMMER_INJECTOR_RETIRED_AT, delivery_insertions,
                                              stammers_were_injected)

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
#: A voice that says "the" seven times mid-line: 6 insertions, none of them a turn's opening.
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


def _turns(turns: list[dict]) -> list[tuple[str, str]]:
    return [(t["speaker"], t["text"]) for t in turns]


#: One turn the injector may stammer (an Owner, 10 words), for the guard tests.
OWNER = [("Owner", "Then close early with me before the rain gets worse.")]
OWNER_HEARD = "Then close early with me before the rain gets worse."


def test_a_master_whose_only_extras_are_the_producers_delivery_is_not_a_finding(gate):
    assert delivery_insertions(_turns(TURNS), DELIVERED) == 6
    assert gate._spoken_not_written_issues(_doc("delivered")) == []


def test_an_invented_clause_beside_the_delivery_is_still_a_major(gate):
    issues = gate._spoken_not_written_issues(_doc("invented"))
    assert [i["sev"] for i in issues] == ["MAJOR"]
    assert "the master says 9 words its script does not" in issues[0]["msg"]
    assert "6 more were opening-word stammers or laughs and sighs, as the producer injects" in issues[0]["msg"]


def test_a_name_spelled_letter_by_letter_is_still_a_major(gate):
    assert delivery_insertions(_turns(SPELLED_TURNS), SPELLED) == 0
    assert [i["sev"] for i in gate._spoken_not_written_issues(_doc("spelled"))] == ["MAJOR"]


def test_a_voice_looping_a_mid_line_word_gets_nothing_back_and_is_a_major(gate):
    assert delivery_insertions(_turns(TURNS), LOOPED) == 0
    assert [i["sev"] for i in gate._spoken_not_written_issues(_doc("looped"))] == ["MAJOR"]


def test_a_repeat_the_script_wrote_is_not_given_back():
    assert delivery_insertions([("Sol", "You’re— you’re always half lit, always whole.")],
                               "You're, you're always half lit, always whole.") == 0


def test_no_stretch_gives_back_more_than_it_inserted():
    """The min() cap: a laugh and a stammer where the voice also dropped a word give back the one net insertion."""
    assert delivery_insertions([("Cook", "It’s not the oven I worry about tonight.")],
                               "Heh, it's, it's the oven I worry about tonight.") == 1


def test_a_doubled_word_the_script_does_not_open_with_still_counts():
    """The script-word guard: a doubled word at a turn's opening that is not the script's word there."""
    assert delivery_insertions(OWNER, "Well, well, " + OWNER_HEARD[0].lower() + OWNER_HEARD[1:]) == 0


def test_a_doubled_word_mid_turn_still_counts():
    """The opening-word guard: the script has "the" there, but the injector only stammers a turn's first word."""
    assert delivery_insertions(OWNER, OWNER_HEARD.replace("before the", "before the the")) == 0


def test_one_stammer_and_one_laugh_per_run():
    assert delivery_insertions(OWNER, "Then, then, then close early with me before the rain gets worse.") == 1
    assert delivery_insertions(OWNER, "Heh, heh, heh, then close early with me before the rain gets worse.") == 1


def test_a_sigh_heard_as_huh_or_hmm_is_given_back_once_per_run():
    """A [sigh] the director places mid-sentence is written "huh" or "hmm": the producer's delivery, not a word."""
    assert delivery_insertions(OWNER, "Then close early with me, huh, before the rain gets worse.") == 1
    assert delivery_insertions(OWNER, "Then close early with me, hmm, hmm, before the rain gets worse.") == 1


def test_a_hesitation_is_not_given_back():
    assert delivery_insertions(OWNER, "Um, uh, then close early with me before the rain gets worse.") == 0


@pytest.mark.parametrize("turns, genre, given_back", [
    (OWNER, None, 1), (OWNER, "drama", 1), (OWNER, "comedy", 0), (OWNER, "standup", 0), (OWNER, "news", 0),
    (OWNER, "educational", 0),
    ([("Narrator", OWNER[0][1])], None, 0),
    ([("Owner", "Then close early, please.")], None, 0),
], ids=["genre-unknown", "drama", "comedy", "standup", "news", "educational", "narrator", "under-six-words"])
def test_a_stammer_is_given_back_only_where_the_injector_stammers(turns, genre, given_back):
    heard = "Then, " + turns[0][1][0].lower() + turns[0][1][1:]
    assert delivery_insertions(turns, heard, genre) == given_back


def test_the_gate_reads_the_genre_from_the_record(gate):
    """News gets no stammer given back (only the two laughs); a story engine's genre outranks the content type, except
    the umbrella "general", which the producer's dispatcher skips for the content type."""
    doc = _doc("delivered")
    pron = doc["stages"]["job-audio"]["qa"]["pronunciation"]
    assert gate._delivery_insertions(doc, pron) == 6
    doc["audio_config"] = {"content_type": "news"}
    assert gate._delivery_insertions(doc, pron) == 2
    doc["preferences"] = {"_story_engine": {"primary_engine": "horror"}}
    assert gate._delivery_insertions(doc, pron) == 6
    doc["preferences"] = {"_story_engine": {"primary_engine": "general"}}
    assert gate._delivery_insertions(doc, pron) == 2
    doc["audio_config"] = {"content_type": "storytelling"}
    assert gate._delivery_insertions(doc, pron) == 6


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


def test_the_producer_injects_no_stammer_any_more(workers_src):
    """The injector is deleted, so ``STAMMER_GENRES`` is the injector as it last ran and the gate gives a stammer back
    only on a job completed before it was retired. A producer that injects again turns this red: mirror its genres and
    move ``STAMMER_INJECTOR_RETIRED_AT``."""
    src = Path(workers_src)
    sources = {p: p.read_text(errors="ignore") for p in src.rglob("*.py")}
    assert any("def compute_wer" in text for text in sources.values()), "the scan read no producer source"
    assert not (src / "workers" / "common" / "disfluency_injector.py").exists()
    injecting = sorted(str(p.relative_to(src)) for p, text in sources.items() if "def inject_disfluenc" in text)
    assert injecting == []


@pytest.mark.parametrize("completed_at, injected", [
    (datetime(2026, 12, 15, 6, 17, 59, tzinfo=timezone.utc), True),
    (datetime(2026, 12, 15, 6, 18, tzinfo=timezone.utc), False),
    (datetime(2026, 12, 15, 6, 17, 59), True),
    ("2026-12-15T06:18:01Z", False),
    ("2026-12-14T09:16:32.184000+00:00", True),
    ("not a time", True),
    (None, True),
], ids=["aware-before", "aware-at", "naive-before", "iso-z-after", "iso-offset-before", "unreadable", "absent"])
def test_the_injector_ran_until_its_retirement(completed_at, injected):
    assert stammers_were_injected(completed_at) is injected


def test_a_job_completed_after_the_retirement_gets_only_its_laughs_and_sighs_back(gate):
    """Four opening-word stammers and two laughs: before the retirement all six are the producer's; after it the two
    laughs are, and the four doubled openings are the voice's own, so the master is a finding again."""
    doc = _doc("delivered")
    pron = doc["stages"]["job-audio"]["qa"]["pronunciation"]
    doc["completed_at"] = STAMMER_INJECTOR_RETIRED_AT - timedelta(seconds=1)
    assert gate._delivery_insertions(doc, pron) == 6
    assert gate._spoken_not_written_issues(doc) == []
    doc["completed_at"] = STAMMER_INJECTOR_RETIRED_AT
    assert gate._delivery_insertions(doc, pron) == 2
    assert delivery_insertions(_turns(TURNS), DELIVERED, stammers_injected=False) == 2
    assert delivery_insertions(OWNER, "Then, then close early with me before the rain gets worse.",
                               stammers_injected=False) == 0
