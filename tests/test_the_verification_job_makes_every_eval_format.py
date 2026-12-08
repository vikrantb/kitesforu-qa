"""create_verification_job.sh makes every request the prompt eval set's series and writeup rows need, NOTHING sent.

Before this, the script could not make four of them: a course of more than 2 episodes (so no episode 4), a corporate
class, an interview-prep course, and a cheat_sheet writeup. Each row of ``eval_set/rows.yaml`` that the courses,
classes, interview-prep or writeups door serves is turned into the script's flags here, dry-run, and its body compared
with the row's preferences and with the api's own request model at origin/main.

Every run is ``--dry-run`` or the sending path with ``curl`` replaced by the flows harness's stub on PATH (dead
endpoint, dummy key, a scratch ACK file). Every id here is synthetic, and every resume is the rows' own synthetic one:
this repository is public. The contract pins read the producers at ``origin/main`` and SKIP, saying so, only when a
checkout or the workers interpreter is absent. Offline and $0.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

QA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QA / "scripts"))
sys.path.insert(0, str(QA / "src"))
import verification_flows  # noqa: E402
import verification_job  # noqa: E402
from kitesforu_qa.prompt_eval.rows import EvalRow, load_rows  # noqa: E402
from producer_tree import workers_python as _workers_python  # noqa: E402
from test_create_verification_job import COURSE_REPLY  # noqa: E402
from test_verification_flows import (API_REPO, COURSE_WORKERS_REPO, FLOWS, OWNER, WORKER_DOORS,  # noqa: E402,F401
                                     _origin_main_file, _worker_check, env_for, harness, interview_prep_stored, posts,
                                     url_of)

ROWS = {row.id: row for row in load_rows(QA / "eval_set" / "rows.yaml")}

#: Per door: the run that makes it, and the flag that sets each preference. A row preference that is neither here nor
#: in :data:`FIXED` is a request the script cannot make, and turns the row's test red.
DOOR_RUNS: Dict[str, Tuple[str, Dict[str, str]]] = {
    "courses": ("--course", {"total_episodes": "--episodes", "episode_duration_min": "--duration", "style": "--style",
                             "tone": "--tone", "target_audience": "--target-audience",
                             "difficulty_level": "--difficulty", "language": "--language"}),
    "classes": ("--class", {"subject": "--subject", "lesson_duration_min": "--duration", "style": "--style",
                            "language": "--language", "category": "--category", "industry": "--industry",
                            "business_objective": "--business-objective"}),
    "interview-prep": ("--interview-prep", {"target_role": "--target-role", "resume_text": "--resume-file",
                                            "job_description_text": "--job-description-file",
                                            "total_episodes": "--episodes", "episode_duration_min": "--duration"}),
    "writeups": ("--writeup", {}),
}
#: The flags that take a file: the row's text is written to one and its path passed.
FILE_FLAGS = ("--resume-file", "--job-description-file")
#: The interview-prep row names the model's older aliases; the body uses the names the form sends, which the model
#: copies them into (``normalize_and_validate``).
BODY_KEY = {"resume_text": "candidate_text", "job_description_text": "target_text"}
#: Per door, the preferences no flag sets: the row's value must be what the body sends anyway, or, for a key the body
#: does not send, the value the door gives it (pinned against the api's own source below).
FIXED = {"courses": {"skip_clarifier"},
         "classes": {"grade_level", "total_lessons", "questions_per_lesson", "generation_mode", "audience_type"},
         "interview-prep": {"style", "language"},
         "writeups": {"formats_requested"}}
INTERVIEW_PREP_UNSENT = {"style": "Interview", "language": "en-US"}

SERIES_AND_WRITEUP_ROWS = sorted(r.id for r in ROWS.values() if r.door in DOOR_RUNS)


def row_args(row: EvalRow, root: Path) -> List[str]:
    """The script's arguments for ``row``: its run, its topic (the interview-prep door has none), one flag per
    preference, the corporate switch and the format, and a synthetic owner where the run refuses any other."""
    run, flags = DOOR_RUNS[row.door]
    args = [run]
    if row.door != "interview-prep":
        args += ["--topic", row.topic]
    for key, value in row.preferences.items():
        flag = flags.get(key)
        if flag in FILE_FLAGS:
            path = root / f"{key}.txt"
            path.write_text(value)
            value = str(path)
        if flag:
            args += [flag, f"{value:g}" if isinstance(value, float) else str(value)]
    if row.preferences.get("audience_type") == "corporate":
        args.append("--corporate")
    if row.door == "writeups":
        (fmt,) = row.preferences["formats_requested"]
        args += ["--writeup-format", fmt]
    if row.door != "writeups":
        args += list(OWNER)
    return args


def env_of(row: EvalRow, workers_src: str) -> Dict[str, str]:
    return {"WORKERS_SRC": workers_src} if row.door != "writeups" else {"KFU_WORKERS_REPO": "/nonexistent"}


def dry_body(harness, row: EvalRow, workers_src: str) -> Dict[str, Any]:
    r = harness.run(*row_args(row, harness.root), "--dry-run", env=env_of(row, workers_src))
    assert r.returncode == 0, (row.id, r.stderr)
    assert harness.calls() == [], "a dry run called a network binary"
    return json.loads(r.stdout)


# ---------------------------------------------------------------------------------------------
# Every series and writeup row is a request the script makes
# ---------------------------------------------------------------------------------------------

def test_the_rows_this_file_covers_are_every_series_and_writeup_row():
    """A course, class, interview-prep or writeup row added to the set is covered here, or this turns red."""
    assert SERIES_AND_WRITEUP_ROWS == sorted(["lesson-course-ep1", "lesson-course-ep4", "lesson-class-grade5",
                                              "lesson-corporate", "lesson-interview-prep", "writeup-linkedin",
                                              "writeup-cheat-sheet"]), SERIES_AND_WRITEUP_ROWS


@pytest.mark.parametrize("row_id", SERIES_AND_WRITEUP_ROWS)
def test_each_row_is_a_request_the_script_makes(harness, workers_src, row_id):
    """The dry run's body carries every preference of the row with the row's value, under the door's own field name;
    a preference the body does not send is the value the door gives it. A lesson row's episode exists in the course."""
    row = ROWS[row_id]
    body = dry_body(harness, row, workers_src)
    _, flags = DOOR_RUNS[row.door]
    unhandled = sorted(set(row.preferences) - set(flags) - FIXED[row.door])
    assert unhandled == [], f"{row_id}: no flag sets {unhandled}"
    for key, want in row.preferences.items():
        if row.door == "interview-prep" and key in INTERVIEW_PREP_UNSENT:
            assert key not in body and INTERVIEW_PREP_UNSENT[key] == want, (row_id, key, want)
            continue
        assert body[BODY_KEY.get(key, key)] == want, (row_id, key, want, body)
    if row.door != "interview-prep":
        assert body["topic"] == row.topic
    if row.episode is not None and "total_episodes" in body:
        assert 1 <= row.episode <= body["total_episodes"], (row_id, row.episode, body["total_episodes"])
    if row.door == "classes" and row.preferences.get("audience_type") != "corporate":
        assert not {"category", "industry", "business_objective"} & set(body), body


def test_the_eval_course_has_an_episode_4():
    """The freeze report's first gap: the course row judges episode 4, and the smallest course has 2."""
    assert ROWS["lesson-course-ep4"].episode == 4 > verification_job.COURSE_EPISODES
    assert ROWS["lesson-course-ep4"].preferences["total_episodes"] <= verification_job.COURSE_EPISODES_MAX


# ---------------------------------------------------------------------------------------------
# The bodies against the api's own request models
# ---------------------------------------------------------------------------------------------

#: The classes of kitesforu-api's routes/interview_prep/crud.py that CreateInterviewPrepRequest is built from.
_INTERVIEW_PREP_MODELS = ("CandidateProfile", "TargetProfile", "PrepOverview", "GapInput", "StrengthInput",
                          "DraftEpisodeInput", "CreateInterviewPrepRequest")

#: Run under the workers interpreter, which carries pydantic and kitesforu_schemas. It is handed the bodies and the
#: interview-prep models' source, and reads every bound from the models themselves.
_MODEL_PROBE = r'''
import json, sys, typing
from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field, model_validator
from kitesforu_schemas import CreateClassRequest, CreateCourseRequest, CreateWriteupRequest, WriteupFormat
given = json.loads(sys.stdin.read())
space = {"BaseModel": BaseModel, "Field": Field, "model_validator": model_validator, "Literal": Literal,
         "Optional": Optional, "datetime": datetime}
exec(given["interview_prep_source"], space)
Prep = space["CreateInterviewPrepRequest"]
MODELS = {"courses": CreateCourseRequest, "classes": CreateClassRequest, "writeups": CreateWriteupRequest,
          "interview-prep": Prep}
def bound(model, name, attr):
    return next((getattr(m, attr) for m in model.model_fields[name].metadata if getattr(m, attr, None) is not None),
                None)
def check(door, body):
    model = MODELS[door]
    try:
        model.model_validate(body)
        error = ""
    except Exception as exc:
        error = str(exc)[:300]
    return {"undeclared": sorted(set(body) - set(model.model_fields)), "error": error}
print(json.dumps({
    "bodies": {k: check(door, body) for k, (door, body) in given["bodies"].items()},
    "course": {"episodes": [bound(CreateCourseRequest, "total_episodes", a) for a in ("ge", "le")],
               "tones": list(typing.get_args(CreateCourseRequest.model_fields["tone"].annotation)),
               "difficulties": list(typing.get_args(CreateCourseRequest.model_fields["difficulty_level"].annotation)),
               "target_audience_max": bound(CreateCourseRequest, "target_audience", "max_length")},
    "class": {"corporate_caps": {n: bound(CreateClassRequest, n, "max_length")
                                 for n in ("category", "industry", "business_objective")},
              "subject_max": bound(CreateClassRequest, "subject", "max_length")},
    "prep": {"episodes": [bound(Prep, "total_episodes", a) for a in ("ge", "le")],
             "duration_max": bound(Prep, "episode_duration_min", "le"),
             "caps": {n: bound(Prep, n, "max_length") for n in ("candidate_text", "target_text", "target_role")},
             "defaults": {n: Prep.model_fields[n].default for n in ("style", "language")}},
    "formats": [f.value for f in WriteupFormat],
}))
'''


def interview_prep_source() -> str:
    """The interview-prep request model and the models it is built from, as their source at api origin/main."""
    source = _origin_main_file(API_REPO, "src/api/routes/interview_prep/crud.py")
    classes = {n.name: n for n in ast.parse(source).body if isinstance(n, ast.ClassDef)}
    missing = [name for name in _INTERVIEW_PREP_MODELS if name not in classes]
    assert not missing, f"routes/interview_prep/crud.py no longer defines {missing}"
    return "\n\n".join(ast.get_source_segment(source, classes[name]) or "" for name in _INTERVIEW_PREP_MODELS)


def test_every_eval_body_is_one_the_apis_own_model_accepts_and_declares(harness, workers_src):
    """Each model drops an undeclared key without an error, so every key each row's body sends is declared, and the
    model accepts the body. The bounds and vocabularies the script refuses by are the models' own."""
    py = _workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv to import pydantic and kitesforu_schemas from (set KFU_WORKERS_PYTHON): "
                    "SKIPPED, not passed")
    bodies = {row_id: (ROWS[row_id].door, dry_body(harness, ROWS[row_id], workers_src))
              for row_id in SERIES_AND_WRITEUP_ROWS}
    probe = subprocess.run([py, "-I", "-c", _MODEL_PROBE], capture_output=True, text=True, timeout=180,
                           input=json.dumps({"bodies": bodies, "interview_prep_source": interview_prep_source()}))
    assert probe.returncode == 0, probe.stderr[-2000:]
    got = json.loads(probe.stdout.strip().splitlines()[-1])
    assert set(got["bodies"]) == set(SERIES_AND_WRITEUP_ROWS), got["bodies"]
    for row_id, result in got["bodies"].items():
        assert result == {"undeclared": [], "error": ""}, (row_id, result)
    assert got["course"] == {"episodes": [verification_job.COURSE_EPISODES, verification_job.COURSE_EPISODES_MAX],
                             "tones": list(verification_job.COURSE_TONES),
                             "difficulties": list(verification_job.COURSE_DIFFICULTIES),
                             "target_audience_max": verification_job.COURSE_TARGET_AUDIENCE_MAX_CHARS}, got["course"]
    assert got["class"] == {"corporate_caps": {key: cap for key, cap in verification_flows.CORPORATE_FIELDS.values()},
                            "subject_max": verification_flows.SUBJECT_MAX_CHARS}, got["class"]
    assert got["prep"] == {"episodes": list(verification_flows.INTERVIEW_PREP_EPISODES),
                           "duration_max": verification_flows.INTERVIEW_PREP_DURATION_MAX,
                           "caps": verification_flows.INTERVIEW_PREP_CAPS,
                           "defaults": INTERVIEW_PREP_UNSENT}, got["prep"]
    assert set(verification_flows.WRITEUP_TARGET_WORDS) <= set(got["formats"]), got["formats"]


def test_the_interview_prep_door_is_the_apis_own():
    """The route, the read route and the reply key are the api's; the door names the course from the role, sends its
    own Interview style whatever the body says (so the body sends none), and builds its course with no tier (so each
    episode is priced at medium)."""
    prep = _origin_main_file(API_REPO, "src/api/routes/interview_prep/crud.py")
    courses = _origin_main_file(API_REPO, "src/api/routes/courses/crud.py")
    doors = verification_flows.INTERVIEW_PREP_DOORS
    assert f'@router.post(\n    "{doors.create}",' in prep, doors.create
    assert '@router.get("/v1/courses/{course_id}")' in courses and doors.read == "/v1/courses/{id}"
    assert "course_id: str" in prep and doors.id_key == "course_id"
    assert 'topic = f"Interview Prep: {role_label} at {company_label}"' in prep
    assert 'role_label = request.target_role or "Target Role"' in prep
    call = prep.split("course_request = CreateCourseRequest(", 1)[1].split("\n        )\n", 1)[0]
    assert "style=PodcastStyle.INTERVIEW," in call and "quality_tier" not in call, call
    assert verification_flows.INTERVIEW_PREP_EPISODE_TIER == verification_job.COURSE_TIER_WHEN_UNSTORED == "medium"
    assert "trigger_curriculum_generation(course.course_id" in prep, "the door no longer starts its own curriculum"


def test_the_writeup_formats_are_the_workers_own_targets():
    """Each format ``--writeup-format`` takes has the target words course-workers' FORMAT_CONFIGS gives it, and every
    one is under the 1500 words of the writeup the high end is priced from."""
    source = _origin_main_file(COURSE_WORKERS_REPO, "src/workers/stages/writeup_generate/worker.py")
    targets = {f: int(w) for f, w in re.findall(r'^    "(\w+)": \{\n(?:.*\n){0,3}?\s*"target_words": (\d+)', source,
                                                flags=re.M)}
    assert len(targets) >= 10, targets
    assert {f: targets.get(f) for f in verification_flows.WRITEUP_TARGET_WORDS} == verification_flows.WRITEUP_TARGET_WORDS
    assert max(verification_flows.WRITEUP_TARGET_WORDS.values()) < 1500


#: Run under the workers interpreter: each class body as CreateClassRequest stores it.
_CLASS_STORED_PROBE = r'''
import json, sys
from kitesforu_schemas import CreateClassRequest
print(json.dumps([CreateClassRequest.model_validate(b).model_dump(mode="json") for b in json.loads(sys.stdin.read())]))
'''


def test_a_corporate_class_is_one_the_class_initiator_runs_and_a_short_subject_is_refused(harness, workers_src):
    """The api stores and starts a class its initiator then refuses, and the trigger still says it started. So the
    corporate body, as the api's model stores it and its own lines publish it, passes the initiator's own
    ``validate_input`` (a corporate class needs no grade); a one-letter subject fails it, and the script refuses it."""
    py = _workers_python()
    if not py:
        pytest.skip("no kitesforu-workers venv (set KFU_WORKERS_PYTHON): SKIPPED, not passed")
    check = _worker_check(*WORKER_DOORS["class"]["stage"])
    corporate = dry_body(harness, ROWS["lesson-corporate"], workers_src)
    assert corporate["grade_level"] == "" and corporate["audience_type"] == "corporate", corporate
    probe = subprocess.run([py, "-I", "-c", _CLASS_STORED_PROBE], capture_output=True, text=True, timeout=120,
                           input=json.dumps([corporate, {**corporate, "subject": "S"}]))
    assert probe.returncode == 0, probe.stderr[-2000:]
    stored, short = json.loads(probe.stdout.strip().splitlines()[-1])
    check(WORKER_DOORS["class"]["message"](stored))
    with pytest.raises(Exception, match="Subject must be at least 2 characters"):
        check(WORKER_DOORS["class"]["message"](short))
    r = harness.run("--class", *OWNER, "--subject", "S", "--dry-run", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 1 and "--subject must hold 2-200 characters" in r.stderr, (r.returncode, r.stderr)
    assert r.stdout == "" and harness.calls() == []


# ---------------------------------------------------------------------------------------------
# The ACK: every new format past the free length refuses without it
# ---------------------------------------------------------------------------------------------

#: The four formats the script could not make, at the eval set's length: their arguments, the ACK reason a run
#: without the ACK is refused with, and the door a run with the ACK reaches.
EVAL_FORMATS = {
    "course of 6": (("--course", *OWNER, "--episodes", "6", "--duration", "10"),
                    "tier=medium duration=10.0min paid_stills=4 ", "/v1/courses"),
    "corporate class": (("--class", *OWNER, "--corporate", "--duration", "10"),
                        "tier=medium duration=10.0min paid_stills=4 est=unknown ", "/v1/classes"),
    "interview-prep": (("--interview-prep", *OWNER, "--duration", "10"),
                       "tier=medium duration=10.0min paid_stills=4 est=unknown ", "/v1/interview-prep"),
    "cheat sheet": (("--writeup", "--writeup-format", "cheat_sheet"), "tier=medium est=unknown ", "/v1/writeups"),
}


def replies_for(harness, name: str, workers_src: str) -> Dict[str, str]:
    """The stub's replies for a run that goes well: the create, the trigger and a read-back of what was sent."""
    if name == "course of 6":
        return {"STUB_POST_RESPONSE": COURSE_REPLY, "WORKERS_SRC": workers_src}
    flow = {"corporate class": "class", "interview-prep": "interview-prep", "cheat sheet": "writeup"}[name]
    body = json.loads(harness.run(*EVAL_FORMATS[name][0], "--dry-run", env=env_for(flow, workers_src)).stdout)
    if flow == "class":
        own = {k: body[k] for k in verification_flows._CLASS_FIELDS}
        settings = {k: v for k, v in body.items() if k not in own}
        harness.statuses([json.dumps({"class_id": "cls_test_1", **own, "status": "syllabus_generation",
                                      "settings": settings})])
    elif flow == "writeup":
        harness.statuses([json.dumps({"writeup_id": "wrt_test_1", "topic": body["topic"], "status": "researching",
                                      "formats_requested": body["formats_requested"]})])
    else:
        harness.statuses([interview_prep_stored(episode_duration_min=10.0)])
    return env_for(flow, workers_src)


@pytest.mark.parametrize("name", list(EVAL_FORMATS))
def test_each_new_format_past_the_free_length_refuses_without_the_ack(harness, workers_src, name):
    """Without the ACK: exit 3, the reason and the price on screen, curl never called. With a fresh one, the same
    arguments reach their door and exit 0: the ACK is the gate, and nothing else stopped the first run."""
    args, reason, door = EVAL_FORMATS[name]
    env = replies_for(harness, name, workers_src)
    refused = harness.run(*args, env=env)
    assert refused.returncode == 3, (refused.returncode, refused.stderr)
    assert f"T4 ESCALATION BLOCKED ({reason})" in refused.stderr, refused.stderr
    assert harness.calls("curl") == [] and refused.stdout == "", "a run that needs the ACK reached curl"
    dry = harness.run(*args, "--dry-run", env=env)
    assert dry.returncode == 0 and f"a real run would need the ACK ({reason})" in dry.stderr, dry.stderr
    harness.fresh_ack()
    sent = harness.run(*args, env=env)
    assert sent.returncode == 0, (sent.returncode, sent.stderr)
    assert url_of(posts(harness)[0]) == f"http://127.0.0.1:9{door}", posts(harness)


# ---------------------------------------------------------------------------------------------
# The refusals: before anything is planned or sent
# ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("args,needle", [
    (("--course", "--episodes", "1"), "--episodes must be 2-20, the bounds POST /v1/courses accepts, got 1"),
    (("--course", "--episodes", "21"), "--episodes must be 2-20"),
    (("--course", "--episodes", "6.5"), "--episodes must be a whole number, got '6.5'"),
    (("--course", "--tone", "loud"), "--tone must be one of professional, casual, academic, conversational"),
    (("--course", "--difficulty", "expert"), "--difficulty must be one of beginner, intermediate, advanced"),
    (("--course", "--target-audience", "x" * 201), "--target-audience holds at most 200 characters, got 201"),
    (("--interview-prep", "--episodes", "2"), "--episodes must be 3-15, the bounds POST /v1/interview-prep accepts"),
    (("--interview-prep", "--episodes", "16"), "--episodes must be 3-15"),
    (("--interview-prep", "--duration", "31"), "--duration must be at most 30 minutes"),
    (("--interview-prep", "--resume-file", "/nonexistent/resume.txt"), "--resume-file '/nonexistent/resume.txt' "
                                                                         "cannot be read"),
    (("--interview-prep", "--target-role", "r" * 201), "the target_role holds 201 characters"),
    (("--class", "--category", "Safety"), "--category sets a corporate class's settings: pass --corporate"),
    (("--writeup", "--writeup-format", "blog_post"), "--writeup-format must be one of linkedin_post, cheat_sheet"),
])
def test_a_value_its_door_would_refuse_is_refused_before_anything_is_sent(harness, workers_src, args, needle):
    harness.fresh_ack()
    owner = () if args[0] == "--writeup" else OWNER
    r = harness.run(*args, *owner, env={"WORKERS_SRC": workers_src, "KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode == 1 and needle in r.stderr, (r.returncode, r.stderr)
    assert "Nothing was sent" in r.stderr and r.stdout == "" and harness.calls() == []


def test_an_empty_resume_file_is_refused(harness, workers_src):
    empty = harness.root / "empty.txt"
    empty.write_text("  \n")
    harness.fresh_ack()
    r = harness.run("--interview-prep", *OWNER, "--resume-file", str(empty), env={"WORKERS_SRC": workers_src})
    assert r.returncode == 1 and "holds no text" in r.stderr and harness.calls() == [], r.stderr


@pytest.mark.parametrize("run,flag", [
    ((), ("--episodes", "6")), ((), ("--corporate",)), ((), ("--writeup-format", "cheat_sheet")),
    ((), ("--target-role", "r")), (("--course", *OWNER), ("--subject", "Science")),
    (("--course", *OWNER), ("--corporate",)), (("--course", *OWNER), ("--motion-clips", "0")),
    (("--writeup",), ("--episodes", "3")), (("--writeup",), ("--subject", "Science")),
    (("--class", *OWNER), ("--writeup-format", "cheat_sheet")), (("--class", *OWNER), ("--episodes", "3")),
    (("--interview-prep", *OWNER), ("--topic", "t")), (("--interview-prep", *OWNER), ("--tier", "low")),
    (("--interview-prep", *OWNER), ("--style", "Interview")), (("--interview-prep", *OWNER), ("--language", "fr-FR")),
    (("--interview-prep", *OWNER), ("--wait",)), (("--interview-prep", *OWNER), ("--subject", "Science")),
])
def test_a_flag_only_another_run_takes_is_refused_before_anything_is_sent(harness, run, flag):
    """Every run, the podcast included, names the flags its request carries; a flag it does not carry would do
    nothing to it."""
    harness.fresh_ack()
    r = harness.run(*run, *flag)
    who = run[0] if run else "a podcast"
    assert r.returncode == 1 and f"{who} does not take {flag[0]}:" in r.stderr, (r.returncode, r.stderr)
    assert harness.calls() == [] and r.stdout == ""


@pytest.mark.parametrize("owner", [(), ("--on-behalf-of", "test_synthetic")])
def test_an_interview_prep_course_without_a_real_owner_is_refused_before_the_ack(harness, workers_src, owner):
    for extra in ((), ("--dry-run",)):
        r = harness.run("--interview-prep", *extra, *owner, env={"WORKERS_SRC": workers_src})
        assert r.returncode == 1 and "--interview-prep needs --on-behalf-of <user_" in r.stderr, r.stderr
        assert "T4 ESCALATION" not in r.stderr and "would need the ACK" not in r.stderr
        assert harness.calls() == [] and r.stdout == ""


# ---------------------------------------------------------------------------------------------
# The interview-prep course: its estimate and its read-back
# ---------------------------------------------------------------------------------------------

def test_an_interview_prep_course_is_priced_as_its_course_and_names_what_it_leaves_out():
    from test_create_verification_job import _IMAGES
    body = json.loads(json.dumps(verification_flows.build_interview_prep_body(duration="10")))
    course = verification_job.course_estimate({"total_episodes": 3, "episode_duration_min": 10.0,
                                               "quality_tier": "medium"}, images=_IMAGES)
    est = verification_flows.interview_prep_estimate(body, images=_IMAGES)
    assert est.low is None and est.high is None, est
    assert est.text.startswith(f"unknown = ~{verification_job._span(course.low, course.high)} priced as a course of 3 "
                               "episode(s) at medium"), est.text
    assert est.text.endswith(f"+ NOT PRICED: {verification_flows.INTERVIEW_PREP_UNPRICED}"), est.text
    assert any(d.startswith("not priced: the interview-prep context") for d in est.detail), est.detail
    assert verification_flows.interview_prep_ack_decision(body) == (True, "tier=medium duration=10.0min "
                                                                          "paid_stills=4 est=unknown ")
    with pytest.raises(verification_job.PricingUnavailable):
        verification_flows.interview_prep_estimate(body, images=None)   # a still it cannot price is a refusal


@pytest.mark.parametrize("stored,needle", [
    (interview_prep_stored(total_episodes=7), "settings.total_episodes: sent 3, stored 7"),
    (interview_prep_stored(episode_duration_min=5.0), "settings.episode_duration_min: sent 0.167, stored 5.0"),
    (interview_prep_stored(topic="Interview Prep: Target Role at Target Company"),
     'topic: sent the role "Junior data analyst", stored the topic "Interview Prep: Target Role at Target Company"'),
])
def test_an_interview_prep_course_stored_other_than_sent_is_exit_6(harness, workers_src, stored, needle):
    harness.fresh_ack()
    harness.statuses([stored])
    r = harness.run(*FLOWS["interview-prep"]["args"], env=env_for("interview-prep", workers_src))
    assert r.returncode == 6 and needle in r.stderr, (r.returncode, r.stderr)
    assert "course_id=course_prep_1" in r.stdout


@pytest.mark.parametrize("snapshot", [None, {"course_id": "course_prep_1"}, {"course_id": "other", "settings": {}}])
def test_an_interview_prep_read_that_is_not_its_course_is_unreadable(snapshot):
    with pytest.raises(verification_flows.UnreadableSnapshot):
        verification_flows.check_stored("interview-prep", {}, snapshot, created_id="course_prep_1")


def test_an_interview_prep_course_stored_as_sent_reads_back_clean():
    sent = verification_flows.build_interview_prep_body(duration="0.167")
    assert verification_flows.check_stored("interview-prep", sent, json.loads(interview_prep_stored()),
                                           created_id="course_prep_1") == []


# ---------------------------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------------------------

def test_help_documents_the_eval_formats(harness):
    r = harness.run("--help")
    assert r.returncode == 0
    for needle in ("--episodes N (2-20", "--tone", "--target-audience", "--difficulty", "--subject S", "--corporate",
                   "--category, --industry and --business-objective", "--writeup-format (linkedin_post or",
                   "cheat_sheet", "--interview-prep", "/v1/interview-prep", "SYNTHETIC resume", "--resume-file",
                   "--job-description-file", "--target-role", "(3-15)", "Every run refuses a flag only another run "
                   "takes"):
        assert needle in r.stdout, needle


def test_the_cost_changelog_records_the_eval_formats():
    sections = (QA / "COST_CHANGELOG.md").read_text().split("\n## ")[1:]
    entry = next((s for s in sections if s.startswith("2026-11-28 — the verification job makes every format the "
                                                      "prompt eval set needs")), "")
    assert entry, [s[:60] for s in sections[:3]]
    for needle in ("`--course --episodes N`", "`--class --corporate`", "`--interview-prep`",
                   "`--writeup-format cheat_sheet`",
                   "scripts/create_verification_job.sh", "scripts/verification_flows.py", "scripts/verification_job.py",
                   "medium", "not priced", "ACK", "Pricing-page implication"):
        assert needle in entry, needle
