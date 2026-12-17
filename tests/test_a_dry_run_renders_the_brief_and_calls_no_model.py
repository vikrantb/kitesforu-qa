"""`story_judge.py --dry-run` prints the brief the judge runs under and calls no model ($0).

Before it, the only way to see what a persona-run judge was told was to pay for a run. The dry run renders the critic
(the persona's brief, or the default editor), the scoring anchors and every family's axes, and for each job given it
says whether the model-family rule refuses it. Firestore reads are free; a model call fails these tests. Every doc
here is synthetic.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import story_judge  # noqa: E402

_SCRIPT = {"dialogue": [{"speaker": "Narrator", "text": "A synthetic line about a night ferry."}]}


@pytest.fixture()
def no_model(monkeypatch):
    def forbidden(*_a, **_k):
        raise AssertionError("the dry run called a model")
    for name in ("call_judge", "classify", "detect_form"):
        monkeypatch.setattr(story_judge, name, forbidden)


def test_the_brief_carries_the_persona_the_anchors_and_every_familys_axes(no_model, capsys):
    assert story_judge.main(["--dry-run", "--persona", "nadia-story-listener"]) == 0
    out = capsys.readouterr().out
    assert out.startswith(story_judge.load_persona("nadia-story-listener"))
    assert "SCORING ANCHORS" in out and "RUTH KELLER" not in out
    for family in story_judge.RUBRICS:
        assert f"AXES WHEN THE PIECE IS {family.upper()}:" in out
        assert all(line in out for line in story_judge._axis_lines(family)), f"{family}'s axes are missing"


def test_the_axes_are_the_ones_the_paid_prompt_lists(no_model):
    """The dry run and the judge prompt share one axis renderer, so the brief shown is the brief sent."""
    for family in story_judge.RUBRICS:
        prompt = story_judge.build_prompt("a synthetic topic", family, 60, "a synthetic transcript", "story")
        assert "\n".join(story_judge._axis_lines(family)) in prompt


def test_without_a_persona_the_brief_is_the_default_editor(no_model, capsys):
    assert story_judge.main(["--dry-run"]) == 0
    assert capsys.readouterr().out.startswith(story_judge.CRITIC_PERSONA)


def test_a_typical_user_is_still_refused_with_a_usage_error(no_model):
    with pytest.raises(SystemExit) as e:
        story_judge.main(["--dry-run", "--persona", "rosa-bakery-owner"])
    assert e.value.code == 2


def test_dry_run_and_selftest_together_are_refused(no_model):
    with pytest.raises(SystemExit) as e:
        story_judge.main(["--dry-run", "--selftest"])
    assert e.value.code == 2


def test_with_jobs_it_reads_each_doc_and_says_which_the_family_rule_refuses(no_model, monkeypatch, capsys):
    from google.cloud import firestore

    docs = {
        "job-gemini": {"outputs": {"script": _SCRIPT}, "stages": {"script": {
            "model_served": "gemini-2.5-flash-lite", "model_served_provider": "google"}}},
        "job-openai": {"outputs": {"script": _SCRIPT}, "stages": {"script": {
            "model_served": "gpt-4.1-mini", "model_served_provider": "openai"}}},
        "job-unscripted": {"stages": {"script": {"model_served": "gemini-2.5-flash-lite"}}},
    }
    reads = []

    class _Db:
        def collection(self, _name):
            return self

        def document(self, job_id):
            reads.append(job_id)
            self._id = job_id
            return self

        def get(self):
            doc = docs.get(self._id)
            return type("Snap", (), {"exists": doc is not None, "to_dict": lambda _s: doc})()

    monkeypatch.setattr(firestore, "Client", lambda *a, **k: _Db())
    rc = story_judge.main(["--dry-run", "job-gemini", "job-openai", "job-absent", "job-unscripted",
                           "--model", "gemini-2.5-flash"])
    out = capsys.readouterr().out
    assert rc == 2, "a job the rule refuses must fail the dry run as it fails the real one"
    assert reads == ["job-gemini", "job-openai", "job-absent", "job-unscripted"]
    assert "job-gemi: REFUSED: the judge model gemini-2.5-flash is a google model" in out
    assert "job-open: gemini-2.5-flash may judge it" in out
    assert "job-abse: not found" in out
    assert "job-unsc: no script text" in out, "judge_job stops on no script before the family check; so must this"

    reads.clear()
    assert story_judge.main(["--dry-run", "job-gemini", "job-openai"]) == 0
    out = capsys.readouterr().out
    assert "job-gemi: gpt-5.4-mini may judge it" in out and "job-open: gemini-2.5-flash may judge it" in out


def test_the_cli_dry_run_exits_0_with_no_credentials_and_no_network():
    """The real entry point, in a fresh process: with no job given it never builds a Firestore client or a token."""
    p = subprocess.run([sys.executable, str(_SCRIPTS / "story_judge.py"), "--dry-run", "--persona", "aarav-audio"],
                       capture_output=True, text=True, timeout=60,
                       env={"PATH": "/nonexistent", "HOME": "/nonexistent", "PYTHONPATH": ""})
    assert p.returncode == 0, p.stderr[-400:]
    assert "Aarav" in p.stdout and "AXES WHEN THE PIECE IS FICTION:" in p.stdout
