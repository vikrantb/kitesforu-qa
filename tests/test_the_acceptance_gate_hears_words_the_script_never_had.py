"""The acceptance gate flags a master that says words its script never had.

A TTS request split mid-sentence can make the model finish the sentence itself, in words no caption shows and no
fact check read. The producer's pronunciation check already counts them (``stages["job-audio"].qa.pronunciation``);
the gate reads that count, and a clean take's speech-recognition noise (a stray word or three) stays below both
floors. Synthetic documents only.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_GATE = Path(__file__).resolve().parents[1] / "scripts" / "acceptance_gate.py"


@pytest.fixture(scope="module")
def gate():
    spec = importlib.util.spec_from_file_location("acceptance_gate_spoken_words", _GATE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _doc(**pron) -> dict:
    return {"stages": {"job-audio": {"qa": {"pronunciation": {"enabled": True, "skipped": False, **pron}}}}}


def test_an_invented_clause_is_a_major(gate):
    issues = gate._spoken_not_written_issues(_doc(insertions=13, word_count_reference=62))
    assert [i["sev"] for i in issues] == ["MAJOR"]
    assert issues[0]["msg"].startswith("SPOKEN, NOT WRITTEN: the master says 13 words its script does not (21% of 62)")
    assert gate._verdict(issues) == "REVIEW"


def test_the_smallest_invented_clause_is_caught(gate):
    assert gate._spoken_not_written_issues(_doc(insertions=5, word_count_reference=79))


@pytest.mark.parametrize("inserted, reference", [(3, 92), (2, 232), (1, 66), (4, 50), (6, 300), (0, 56)])
def test_recognition_noise_on_a_clean_take_is_not_a_finding(gate, inserted, reference):
    assert gate._spoken_not_written_issues(_doc(insertions=inserted, word_count_reference=reference)) == []


@pytest.mark.parametrize("doc", [
    {},
    {"stages": {"job-audio": {"qa": {}}}},
    _doc(insertions=13, word_count_reference=62, skipped=True),
    _doc(insertions=13, word_count_reference=62, enabled=False),
    _doc(insertions=13, word_count_reference=0),
    _doc(insertions="many", word_count_reference=62),
])
def test_a_check_that_did_not_run_or_left_no_counts_says_nothing(gate, doc):
    assert gate._spoken_not_written_issues(doc) == []


# A synthetic script that writes its numbers in digits, and a master that says it exactly, the numbers spelled out
# as speech recognition writes them. The counts are what the producer's ``compute_wer`` (kitesforu-workers
# ``stages/audio/quality/pronunciation.py``) returns for this reference and transcript: 16 insertions, 29 words.
DIGITS_TURNS = [{"speaker": "Host", "text": "In 2026 the library lent 1,234 books, up 1.5% on the year before."},
                {"speaker": "Guest", "text": "That is 3,500 more than in 1998, and 42% of them were for children."}]
SAID_EXACTLY = ("In twenty twenty six the library lent one thousand two hundred thirty four books, up one point five "
                "percent on the year before. That is three thousand five hundred more than in nineteen ninety eight, "
                "and forty two percent of them were for children.")
# The same master with a clause nobody wrote: the producer counts 26 insertions against the same 29 words.
SAID_WITH_A_CLAUSE = SAID_EXACTLY.replace(
    "on the year before.", "on the year before, and nobody knows why the mayor stayed silent about it all.")


# A TTS loop that says "1,234" three times (28 insertions), and years nobody wrote beside "2026" (26 insertions).
SAID_THE_NUMBER_THREE_TIMES = SAID_EXACTLY.replace(
    "one thousand two hundred thirty four books", ", ".join(["one thousand two hundred thirty four"] * 3) + " books")
SAID_INVENTED_YEARS = SAID_EXACTLY.replace(
    "In twenty twenty six the library", "In twenty twenty six, or maybe twenty twenty five, or even twenty twenty four, "
    "the library")


def _digits_doc(transcript: str, insertions: int) -> dict:
    doc = _doc(insertions=insertions, word_count_reference=29, transcript=transcript)
    return {**doc, "outputs": {"script": {"dialogue": DIGITS_TURNS}}}


def test_a_master_that_says_its_digit_written_numbers_aloud_is_not_a_finding(gate):
    assert gate._spoken_not_written_issues(_digits_doc(SAID_EXACTLY, insertions=16)) == []


def test_an_invented_clause_beside_spelled_numbers_is_still_a_major(gate):
    issues = gate._spoken_not_written_issues(_digits_doc(SAID_WITH_A_CLAUSE, insertions=26))
    assert [i["sev"] for i in issues] == ["MAJOR"]
    assert "numbers the script writes in digits, spelled out" in issues[0]["msg"]
    said = int(issues[0]["msg"].split("the master says ")[1].split()[0])
    assert 5 <= said <= 11, issues[0]["msg"]      # the clause is 11 words; the producer's count shifts a few


def test_without_a_transcript_the_count_is_read_as_stored(gate):
    doc = _digits_doc(SAID_EXACTLY, insertions=16)
    doc["stages"]["job-audio"]["qa"]["pronunciation"].pop("transcript")
    assert [i["sev"] for i in gate._spoken_not_written_issues(doc)] == ["MAJOR"]


@pytest.mark.parametrize("transcript, insertions", [(SAID_THE_NUMBER_THREE_TIMES, 28), (SAID_INVENTED_YEARS, 26)],
                         ids=["number-said-three-times", "invented-years-beside-a-digit"])
def test_number_words_beyond_what_the_digits_spell_are_still_a_major(gate, transcript, insertions):
    issues = gate._spoken_not_written_issues(_digits_doc(transcript, insertions=insertions))
    assert [i["sev"] for i in issues] == ["MAJOR"], issues


@pytest.mark.parametrize("reference, flagged", [(125, True), (126, False)])
def test_the_share_floor_is_four_percent_of_the_script(gate, reference, flagged):
    assert bool(gate._spoken_not_written_issues(_doc(insertions=5, word_count_reference=reference))) is flagged


# A turn that opens on a digit-written number: a speaker label in front of it would sit in the stretch the recognizer
# spelled out, where the producer's reference (``spoken_reference``: no speaker labels) has none.
OPENS_ON_A_NUMBER = [{"speaker": "Host", "text": "The fair drew a crowd."},
                     {"speaker": "Guest", "text": "3,500 people came."}]
SAID_OPENING_NUMBER = "The fair drew a crowd. Three thousand five hundred people came."


def test_the_spelled_numbers_are_counted_against_the_script_with_no_speaker_labels(gate):
    from kitesforu_qa.number_spelling import spelled_number_insertions

    doc = {**_doc(insertions=3, word_count_reference=8, transcript=SAID_OPENING_NUMBER),
           "outputs": {"script": {"dialogue": OPENS_ON_A_NUMBER}}}
    unlabelled = "The fair drew a crowd. 3,500 people came."
    assert spelled_number_insertions(unlabelled, SAID_OPENING_NUMBER) == 3
    assert gate._spelled_number_insertions(doc, doc["stages"]["job-audio"]["qa"]["pronunciation"]) == 3
