"""story_judge never has a script judged by a model of the family that wrote it, and checks before any model call.

Every persona file declared `model_family_must_differ_from_generator: true` and no code read it, while the producer
routes script writing across three families and the judge's default is Gemini: a Gemini-written script was graded by
Gemini. The writer is read from the job doc (`kitesforu_qa.script_writer`) and the rule holds for every reviewer, the
default critic included, so it is code rather than a per-persona key. Without --model, a script a Google model wrote is
judged by the OpenAI judge rather than by no one. Every doc here is synthetic.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import story_judge  # noqa: E402
from kitesforu_qa.script_writer import ScriptWriter, model_family, script_writers  # noqa: E402

_SCRIPT = {"dialogue": [{"speaker": "Narrator", "text": "A synthetic line about a lighthouse keeper and her cat."}]}


def _doc(**script_stage) -> dict:
    return {"topic": "a synthetic topic", "outputs": {"script": _SCRIPT}, "stages": {"script": script_stage}}


class _Snap:
    def __init__(self, doc):
        self._doc = doc
        self.exists = doc is not None

    def to_dict(self):
        return self._doc


class _FakeDb:
    """A read-only stand-in for the Firestore client: ``collection().document(id).get()`` and nothing else."""

    def __init__(self, docs: dict):
        self.docs, self.reads = docs, []

    def collection(self, name):
        assert name == "podcast_jobs"
        return self

    def document(self, job_id):
        self.reads.append(job_id)
        self._id = job_id
        return self

    def get(self):
        return _Snap(self.docs.get(self._id))


@pytest.fixture()
def no_model(monkeypatch):
    """Any model call fails the test."""
    def forbidden(*_a, **_k):
        raise AssertionError("a model was called")
    monkeypatch.setattr(story_judge, "call_judge", forbidden)
    monkeypatch.setattr(story_judge, "classify", forbidden)


class TestTheWriterIsReadFromTheDoc:
    def test_the_shipped_take_and_the_expansion_are_both_writers(self):
        doc = _doc(model_served="gpt-4.1-mini", model_served_provider="openai", model_chosen="gemini-2.5-flash-lite",
                   model_provider="google", expansion_model_served="claude-sonnet-4-6",
                   expansion_model_served_provider="anthropic")
        assert script_writers(doc) == [
            ScriptWriter("gpt-4.1-mini", "openai", "stages.script.model_served"),
            ScriptWriter("claude-sonnet-4-6", "anthropic", "stages.script.expansion_model_served"),
        ], "the selection was read although the served writer is recorded"

    @pytest.mark.parametrize("served", [None, ""], ids=["null", "empty"])
    def test_the_selection_stands_in_only_when_no_served_writer_is_recorded(self, served):
        doc = _doc(model_served=served, model_chosen="gemini-2.5-flash-lite", model_provider="google",
                   expansion_model_served=None)
        assert script_writers(doc) == [ScriptWriter("gemini-2.5-flash-lite", "google", "stages.script.model_chosen")]

    @pytest.mark.parametrize("doc", [{}, {"stages": None}, {"stages": {"script": "x"}}, _doc()],
                             ids=["no-stages", "null-stages", "scalar-script", "empty-script"])
    def test_a_doc_that_names_no_writer_yields_none(self, doc):
        assert script_writers(doc) == []

    @pytest.mark.parametrize("model, provider, family", [
        ("gemini-2.5-flash", None, "google"), ("claude-sonnet-4-6", None, "anthropic"), ("gpt-4.1-mini", None, "openai"),
        ("o4-mini", None, "openai"), ("gemini-2.5-flash", "openai", "google"), ("house-model-1", "Anthropic", "anthropic"),
        ("house-model-1", None, None), ("", "", None),
    ])
    def test_the_family_comes_from_the_model_id_else_the_provider(self, model, provider, family):
        assert model_family(model, provider) == family


class TestTheRefusal:
    def test_the_default_judge_is_refused_on_a_script_its_family_wrote(self):
        why = story_judge.same_family_refusal(story_judge.DEFAULT_JUDGE_MODEL, _doc(
            model_served="gemini-2.5-flash-lite", model_served_provider="google"))
        assert "google model wrote this script" in why and "gemini-2.5-flash-lite" in why


class TestTheJudgeIsOfAnotherFamily:
    def test_a_script_a_google_model_wrote_is_judged_by_the_openai_judge(self):
        doc = _doc(model_served="gemini-2.5-flash-lite", model_served_provider="google")
        assert story_judge.judge_for(doc, None) == ("gpt-5.4-mini", "")

    def test_any_other_script_is_judged_by_the_default(self):
        for served in ("gpt-4.1-mini", "claude-sonnet-4-6"):
            assert story_judge.judge_for(_doc(model_served=served), None) == (story_judge.DEFAULT_JUDGE_MODEL, "")

    def test_a_script_both_judges_families_wrote_is_refused(self):
        judge, why = story_judge.judge_for(_doc(
            model_served="gemini-2.5-flash-lite", expansion_model_served="gpt-4.1-mini"), None)
        assert judge is None and "no judge story_judge can call is independent" in why

    def test_an_asked_for_model_is_held_to_the_rule_and_never_swapped(self):
        doc = _doc(model_served="gemini-2.5-flash-lite", model_served_provider="google")
        judge, why = story_judge.judge_for(doc, "gemini-2.5-pro")
        assert judge is None and "pass a --model of another family, or none" in why
        assert story_judge.judge_for(doc, "gpt-4.1") == ("gpt-4.1", "")

    def test_another_familys_script_is_allowed(self):
        assert story_judge.same_family_refusal("gemini-2.5-flash", _doc(
            model_served="gpt-4.1-mini", model_served_provider="openai")) == ""

    def test_an_expansion_by_the_judges_family_is_refused_too(self):
        why = story_judge.same_family_refusal("gemini-2.5-flash", _doc(
            model_served="claude-sonnet-4-6", model_served_provider="anthropic",
            expansion_model_served="gemini-2.5-flash-lite", expansion_model_served_provider="google"))
        assert "stages.script.expansion_model_served" in why

    @pytest.mark.parametrize("stage", [{}, {"model_served": "house-model-1"}], ids=["no-writer", "unknown-family"])
    def test_a_writer_that_cannot_be_compared_is_refused_rather_than_guessed(self, stage):
        assert "refusing rather than guessing" in story_judge.same_family_refusal("gemini-2.5-flash", _doc(**stage))


class TestJudgeJobRefusesBeforeAnyModelCall:
    def test_a_same_family_job_raises_and_no_model_is_called(self, no_model):
        db = _FakeDb({"job-g": _doc(model_served="gemini-2.5-flash-lite", model_served_provider="google")})
        with pytest.raises(story_judge.SameFamilyJudge, match="google model wrote this script"):
            story_judge.judge_job(db, "job-g", "gemini-2.5-flash", "nadia-story-listener")
        assert db.reads == ["job-g"]

    def test_the_default_critic_is_held_to_the_same_rule(self, no_model):
        db = _FakeDb({"job-g": _doc(model_served="gemini-2.5-flash-lite", model_served_provider="google")})
        with pytest.raises(story_judge.SameFamilyJudge):
            story_judge.judge_job(db, "job-g", "gemini-2.5-flash", None)

    def test_another_familys_job_goes_on_to_the_model(self, monkeypatch):
        """POSITIVE CONTROL: the refusal is about the family, not a check that stops every job."""
        calls = []
        monkeypatch.setattr(story_judge, "classify", lambda *a, **k: calls.append("classify") or ("fiction", "story"))
        monkeypatch.setattr(story_judge, "call_judge", lambda *a, **k: calls.append("judge") or {"overall": 5})
        db = _FakeDb({"job-o": _doc(model_served="gpt-4.1-mini", model_served_provider="openai")})
        res = story_judge.judge_job(db, "job-o", "gemini-2.5-flash", "nadia-story-listener")
        assert calls == ["classify", "judge"] and res["overall"] == 5


class TestTheCli:
    def test_a_refused_job_exits_2_with_the_named_refusal_and_the_allowed_one_is_judged(self, monkeypatch, capsys):
        from google.cloud import firestore

        db = _FakeDb({"job-g": _doc(model_served="gemini-2.5-flash-lite", model_served_provider="google"),
                      "job-o": _doc(model_served="gpt-4.1-mini", model_served_provider="openai")})
        monkeypatch.setattr(firestore, "Client", lambda *a, **k: db)
        judged = []
        monkeypatch.setattr(story_judge, "classify", lambda *a, **k: ("fiction", "story"))
        monkeypatch.setattr(story_judge, "call_judge", lambda *a, **k: judged.append(1) or {"overall": 4})
        rc = story_judge.main(["job-g", "job-o", "--model", "gemini-2.5-flash"])
        err = capsys.readouterr().err
        assert rc == 2
        assert "REFUSED job-g: the judge model gemini-2.5-flash is a google model" in err
        assert "REFUSED 1 of 2 job(s)" in err and len(judged) == 1

    def test_without_a_model_every_job_is_judged_by_a_family_that_did_not_write_it(self, monkeypatch, capsys):
        from google.cloud import firestore

        db = _FakeDb({"job-g": _doc(model_served="gemini-2.5-flash-lite", model_served_provider="google"),
                      "job-o": _doc(model_served="gpt-4.1-mini", model_served_provider="openai")})
        monkeypatch.setattr(firestore, "Client", lambda *a, **k: db)
        asked = []
        monkeypatch.setattr(story_judge, "classify", lambda t, topic, model: asked.append(("classify", model))
                            or ("fiction", "story"))
        monkeypatch.setattr(story_judge, "call_judge", lambda prompt, model: asked.append(("judge", model))
                            or {"overall": 4})
        assert story_judge.main(["job-g", "job-o"]) == 0
        assert asked == [("classify", "gpt-5.4-mini"), ("judge", "gpt-5.4-mini"),
                         ("classify", "gemini-2.5-flash"), ("judge", "gemini-2.5-flash")]
        assert "judge=gpt-5.4-mini" in capsys.readouterr().out
