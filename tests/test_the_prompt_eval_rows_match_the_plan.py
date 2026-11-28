"""The eval set's rows are the plan's 26, grouped as its table groups them, and every row is usable as written.

Plan: kitesforu-docs proposals/prompt-architecture-2026-11-27/PLAN.md, section 3 "The fixed blind eval set".
"""

from collections import Counter
from pathlib import Path

import pytest
import yaml

from kitesforu_qa.prompt_eval.rows import DEFAULT_ROWS_FILE, RowError, load_rows, parse_row

REPO_ROOT = Path(__file__).resolve().parents[1]
PERSONAS_DIR = REPO_ROOT / "hero_users" / "personas"

# The plan's table, group by group.
PLAN_GROUPS = {"shorts": 6, "long-two-host": 3, "long-solo": 3, "fiction": 4, "other-speakers": 2, "lessons": 5,
               "writeups": 2, "language": 1}


def personas() -> dict[str, str]:
    """Persona name -> harshness, from the persona files."""
    found = {}
    for path in PERSONAS_DIR.glob("*.yaml"):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        found[doc["name"]] = doc["harshness"]
    return found


ROWS = load_rows()


def test_the_set_has_the_plans_26_rows_in_its_groups():
    assert len(ROWS) == 26
    assert Counter(r.group for r in ROWS) == PLAN_GROUPS


def test_every_judge_is_a_persona_in_the_role_its_harshness_gives():
    known = personas()
    assert {"Rosa", "Dev", "Walter", "Grace"} <= {n for n, h in known.items() if h == "typical"}, "persona probe"
    for row in ROWS:
        for name in row.typical_judges:
            assert known.get(name) == "typical", f"{row.id}: typical judge {name} is {known.get(name)}"
        for name in row.expert_judges:
            assert known.get(name) == "high", f"{row.id}: expert {name} is {known.get(name)}"


def test_no_row_carries_a_job_id_in_this_public_file():
    assert all(r.source_job == "" for r in ROWS), "source_job is filled only in the private fixtures copy"


def test_the_two_course_rows_are_one_course_at_episodes_1_and_4():
    by_id = {r.id: r for r in ROWS}
    ep1, ep4 = by_id["lesson-course-ep1"], by_id["lesson-course-ep4"]
    assert (ep1.door, ep1.topic, ep1.preferences) == (ep4.door, ep4.topic, ep4.preferences)
    assert (ep1.episode, ep4.episode) == (1, 4)


def test_the_plans_named_rows_are_present():
    by_format = {r.format for r in ROWS}
    for fmt in ("three-speaker panel", "interview", "bedtime monologue", "audio drama", "horror drama",
                "comedy drama", "debate", "class lesson", "corporate lesson", "interview-prep lesson",
                "linkedin post", "cheat sheet", "two-host explainer in Hindi"):
        assert fmt in by_format, fmt
    assert {r.preferences.get("language") for r in ROWS if r.group == "language"} == {"hi-IN"}
    assert next(r for r in ROWS if r.id == "lesson-class-grade5").preferences["grade_level"] == "Grade 5"


def test_any_resume_in_a_row_says_it_is_synthetic():
    resumes = [r.preferences["resume_text"] for r in ROWS if "resume_text" in r.preferences]
    assert resumes, "no interview-prep row found"
    assert all(text.startswith("SYNTHETIC") for text in resumes)


def _raw_row(**changes):
    doc = yaml.safe_load(DEFAULT_ROWS_FILE.read_text(encoding="utf-8"))
    raw = dict(doc["rows"][0])
    raw.update(changes)
    return raw


def test_a_real_row_parses():
    assert parse_row(_raw_row()).id == "short-ai-next-word"


@pytest.mark.parametrize("changes, refusal", [
    ({"preferences": {"duration_min": 0.6, "style": "Explainer", "duraton_min": 1}}, "not fields"),
    ({"length": {"seconds": 90}}, "length is 1.5 min"),
    ({"length": {"words": 90}}, "seconds or minutes"),
    ({"group": "podcasts"}, "group"),
    ({"judges": {"typical": [], "experts": ["Sofia"]}}, "typical judge"),
    ({"episode": 2}, "only a course"),
    ({"source_job": None}, "source_job"),
    ({"id": "Short AI"}, "slug"),
], ids=["undeclared-preference", "length-disagrees", "words-on-audio", "unknown-group", "no-typical-judge",
        "episode-on-a-podcast", "source-job-null", "id-not-a-slug"])
def test_a_row_the_harness_cannot_use_is_refused(changes, refusal):
    with pytest.raises(RowError, match=refusal):
        parse_row(_raw_row(**changes))
