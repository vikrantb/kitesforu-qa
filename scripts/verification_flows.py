#!/usr/bin/env python3
"""Every flow the verification job creates beside a podcast or a ``--course``, from its request to its read-back.

``create_verification_job.sh --class``, ``--writeup``, ``--interview-prep``, ``--course-video-export <course_id>`` and
``--scorm-export <class_id>`` each make the smallest request their api door accepts, or the one the prompt eval set
needs (a corporate class, a cheat sheet, an interview-prep course from a synthetic resume). Per flow, this module owns
the body, the :class:`Doors` it is POSTed to and read back on, the estimate and the ACK decision computed from the
serialized body, and the comparison of what the api stored with what was sent. The shell owns the arguments, auth,
the POSTs and the exit codes, as it does for a podcast and a course. Two commands:

``plan``          the body, its doors, its estimate and its ACK decision, as one JSON object;
``check-stored``  every way the stored request differs from the one sent, one per line.

THE FIVE DOORS (kitesforu-api origin/main, kitesforu-schemas 2.86.0, the version the api locks)
----------------------------------------------------------------------------------------------
* **A class** is two POSTs. ``POST /v1/classes`` (``CreateClassRequest``) writes a $0 draft and is not behind the
  creation gate; ``POST /v1/classes/{id}/curriculum/generate`` (``services/classes/generation.py``
  ``start_curriculum_generation``) is gated and publishes class-initiate. In ``autopilot``, the default this body
  pins, the syllabus worker publishes class-orchestrate itself once the curriculum is saved (kitesforu-course-workers
  ``class_syllabus/worker.py``), so that one trigger runs the whole class: ``POST /v1/classes/{id}/generate`` would
  start the lessons a second time.
* **A writeup** is two POSTs. ``POST /v1/writeups`` (``CreateWriteupRequest``) writes a $0 draft;
  ``POST /v1/writeups/{id}/generate`` charges and publishes writeup-research.
* **An interview-prep course** is one POST, ``POST /v1/interview-prep`` (``CreateInterviewPrepRequest``, local to the
  api): gated, it creates the course and publishes its curriculum generation itself. Read back on
  ``GET /v1/courses/{id}``.
* **A course's continuous-video export** is one POST with no body, ``POST /v1/courses/{id}/continuous-video``:
  owner-only, no creation gate, zero credits (``routes/courses/export.py``). It queues the media-concat worker, which
  stitches the lesson masters the course already rendered.
* **A class's SCORM export** is one POST of ``{}``, ``POST /v1/classes/{id}/export/scorm``: the request model's
  defaults, in the JSON body the frontend sends. Owner-only, for a completed or partial class, charged in credits
  (``routes/scorm/packages.py``). It queues the lms-export worker, which zips what the class already holds, and is
  read back on ``GET /v1/scorm/packages/{package_id}``.

Offline and $0: ``plan`` reads a local workers tree (a class's lessons may buy paid stills) and ``check-stored``
reads text handed to it. No command here makes a network call.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import verification_job as vj

FLOWS = ("class", "writeup", "interview-prep", "video-export", "scorm-export")

#: The reason a flow whose estimate holds an unpriced term gives the ACK gate: an approval must never price an
#: unknown as $0, so the price shown says what it leaves out and the run needs the ACK.
UNPRICED_REASON = "est=unknown"

#: The shortest topic the workers run. course-workers' class initiator refuses a topic under 3 characters, and its
#: writeup research stage one under 3 once stripped (``validate_input`` in each), after the api accepted it: the class
#: door takes 1 character, the writeup door 3 unstripped. A topic the worker refuses is a class or writeup whose
#: trigger says it started and that never runs, so the plan refuses it before anything is sent.
TOPIC_MIN_CHARS = 3
#: The course-workers stage each flow's trigger reaches first, the one that refuses a shorter topic.
_FIRST_STAGE = {"class": "class initiator", "writeup": "writeup research stage"}

#: gpt-4o's $ per 1M input and output tokens: kitesforu-course-workers ``common/pricing.py``. gpt-4o has no
#: ``model_catalog.csv`` row, so the course-workers fallback maps hold its rate.
GPT_4O_USD_PER_MILLION = (2.50, 10.00)

#: The calls a class or writeup makes for its cover, which no estimate here prices. course-workers' class initiator and
#: writeup research stage each acquire one through kitesforu-covercore, and the code caps no candidate image's size.
COVER_CALLS = "the cover's 1 concept call and up to 4 vision checks (gpt-4.1-mini)"
COVER_DETAIL = ("not priced: the cover (kitesforu-covercore): 1 concept call (at most 200 output tokens) and up to 4 "
                "vision relevance checks (at most 20 output tokens each, plus a candidate image whose size the code "
                "does not cap), all gpt-4.1-mini")


def refuse_a_topic_the_worker_refuses(flow: str, topic: str) -> None:
    # The writeup stage strips the topic before it counts; the class initiator counts it as sent.
    counted, besides = (topic.strip(), " besides spaces") if flow == "writeup" else (topic, "")
    if len(counted) < TOPIC_MIN_CHARS:
        raise ValueError(f"--topic must hold at least {TOPIC_MIN_CHARS} characters{besides}, got {topic!r}: "
                         f"course-workers' {_FIRST_STAGE[flow]} refuses a shorter one, and the {flow} never runs")


@dataclass(frozen=True)
class Doors:
    """Where a flow is POSTed and read back. ``{id}`` stands for the id the create's reply names (``id_key``)."""
    noun: str            # what the create makes, in the script's messages
    create: str          # the route POSTed first
    id_key: str          # the reply key naming what the create made
    read: str            # the route its stored request is read back on, and the status URL printed
    trigger: str = ""    # the route POSTed second, when the create makes only a draft
    started: str = ""    # the phrase the trigger's reply carries when generation started (lower case)


# ---------------------------------------------------------------------------------------------
# A class: the smallest one POST /v1/classes accepts, run by its one curriculum trigger
# ---------------------------------------------------------------------------------------------

#: The fewest lessons and quiz questions ``CreateClassRequest`` accepts: ``total_lessons`` and
#: ``questions_per_lesson`` are both ``Field(ge=3)``. Its ``lesson_duration_min`` floor is 10 s, the script's default.
CLASS_LESSONS = 3
CLASS_QUESTIONS_PER_LESSON = 3
#: ``subject`` is required (``min_length=1``) and reaches the curriculum prompt. Synthetic, like the default topic.
#: ``--subject`` replaces it. The api takes 1 character and course-workers' class initiator refuses one under 2
#: ("Subject must be at least 2 characters", ``validate_input``), so the plan refuses it before anything is sent.
CLASS_SUBJECT = "General"
SUBJECT_MIN_CHARS = 2
SUBJECT_MAX_CHARS = 200
#: A K-12 class must name its grade. ``CreateClassRequest`` defaults ``grade_level`` to "" and ``audience_type`` to
#: k12, and the api stores that class and starts it, but course-workers' class initiator refuses it ("grade_level is
#: required for K-12 classes", ``validate_input``), so the class would sit in syllabus_generation with nothing running.
#: Grade 5 is one of the grades the K-12 form offers (kitesforu-frontend ``hooks/useClassForm.ts`` GRADE_LEVELS).
CLASS_AUDIENCE = "k12"
CLASS_GRADE_LEVEL = "Grade 5"
#: ``--corporate``: a corporate class names no grade. It sends ``grade_level`` "" as the class form does, and the
#: initiator then prompts with "Professional". Its three corporate settings, sent when given, and each one's cap in
#: ``CreateClassRequest``. ``options_per_question`` is not sent, so the api gives a corporate class its 4 options.
CORPORATE_AUDIENCE = "corporate"
CORPORATE_FIELDS = {"--category": ("category", 100), "--industry": ("industry", 100),
                    "--business-objective": ("business_objective", 500)}

CLASS_DOORS = Doors(noun="class", create="/v1/classes", id_key="class_id", read="/v1/classes/{id}",
                    trigger="/v1/classes/{id}/curriculum/generate", started="curriculum generation started")

#: The tier every lesson runs at. ``CreateClassRequest`` has no ``quality_tier``, so the class doc stores none, the
#: orchestrator creates each lesson job naming none (course-workers ``class_orchestrator/worker.py``), and
#: ``podcast_services.create_job`` stores and runs a job that names none at medium: the course mode's
#: ``COURSE_TIER_WHEN_UNSTORED``, the same fact.
LESSON_TIER = vj.COURSE_TIER_WHEN_UNSTORED

#: Each class LLM call's output cap: ``max_tokens=4000`` on the syllabus call (course-workers ``class_syllabus``) and
#: on each quiz call (``class_orchestrator/quiz_generator.py``).
CLASS_CALL_MAX_TOKENS = 4000


@dataclass(frozen=True)
class MeasuredCall:
    """One kind of class LLM call in the private backup of the classes deleted on 2026-11-08 (read-only, aggregates
    only): how many record their token counts, every one gpt-4o, and $ per call at :data:`GPT_4O_USD_PER_MILLION`."""
    n: int
    median_usd: float
    max_usd: float
    max_input_tokens: int


#: 14 of the backup's 50 classes record their syllabus call, and all 131 quiz docs their quiz call.
SYLLABUS_CALL = MeasuredCall(n=14, median_usd=0.00937, max_usd=0.01698, max_input_tokens=939)
QUIZ_CALL = MeasuredCall(n=131, median_usd=0.01260, max_usd=0.02497, max_input_tokens=1552)


def capped_call_usd(input_tokens: int) -> float:
    """One gpt-4o call with its output at :data:`CLASS_CALL_MAX_TOKENS`. The code caps no input, so the caller names
    it."""
    rate_in, rate_out = GPT_4O_USD_PER_MILLION
    return (input_tokens * rate_in + CLASS_CALL_MAX_TOKENS * rate_out) / 1_000_000


def class_llm_usd(quizzes: int) -> Tuple[float, float, float]:
    """The syllabus call and ``quizzes`` quiz calls, as ``(at the medians, at the maxima, capped)``: the measured
    calls, and every output at the code's cap with the input at the measured maximum."""
    return (SYLLABUS_CALL.median_usd + quizzes * QUIZ_CALL.median_usd,
            SYLLABUS_CALL.max_usd + quizzes * QUIZ_CALL.max_usd,
            capped_call_usd(SYLLABUS_CALL.max_input_tokens) + quizzes * capped_call_usd(QUIZ_CALL.max_input_tokens))


def build_class_body(*, topic: str, duration: str, style: str, language: str, subject: str = "",
                     corporate: bool = False, corporate_settings: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """The ``POST /v1/classes`` body. Every key is a declared ``CreateClassRequest`` field: the model drops an
    undeclared key without an error. ``corporate_settings`` maps a :data:`CORPORATE_FIELDS` flag to its value."""
    subject = subject or CLASS_SUBJECT
    if not SUBJECT_MIN_CHARS <= len(subject) <= SUBJECT_MAX_CHARS:
        raise ValueError(f"--subject must hold {SUBJECT_MIN_CHARS}-{SUBJECT_MAX_CHARS} characters, got {subject!r}: "
                         "course-workers' class initiator refuses a shorter one, and the api a longer one")
    given = {flag: value for flag, value in (corporate_settings or {}).items() if value}
    if given and not corporate:
        raise ValueError(f"{', '.join(given)} set{'s' if len(given) == 1 else ''} a corporate class's settings: pass "
                         "--corporate")
    body: Dict[str, Any] = {
        "topic": topic,
        "subject": subject,
        "grade_level": "" if corporate else CLASS_GRADE_LEVEL,
        "total_lessons": CLASS_LESSONS,
        "lesson_duration_min": float(duration),
        "questions_per_lesson": CLASS_QUESTIONS_PER_LESSON,
        "style": style,
        "language": language,
        "generation_mode": "autopilot",
        "audience_type": CORPORATE_AUDIENCE if corporate else CLASS_AUDIENCE,
    }
    for flag, (key, cap) in CORPORATE_FIELDS.items():
        if flag in given:
            if len(given[flag]) > cap:
                raise ValueError(f"{flag} holds at most {cap} characters, got {len(given[flag])}")
            body[key] = given[flag]
    return body


def class_quiz_calls(body: Dict[str, Any]) -> int:
    """One quiz per audio lesson and a cumulative one: the syllabus worker interleaves them (``_interleave_quiz_slots``)
    whatever ``quiz_enabled`` says, which no course-workers code reads."""
    return int(body["total_lessons"]) + 1


def class_lesson_body(body: Dict[str, Any]) -> Dict[str, Any]:
    """One lesson job, in the keys :func:`verification_job.estimate` reads: an orchestrated episode at
    :data:`LESSON_TIER` with the paid stills a real owner's never-asked episode may buy."""
    return vj.implied_episode_body(float(body["lesson_duration_min"]), LESSON_TIER)


def class_estimate(body: Dict[str, Any], *, images: Optional[vj.ImageQuote]) -> vj.Estimate:
    """The lessons are priced as the episodes the orchestrator creates, and the syllabus and quiz calls from their
    measurements and the code's caps. The cover's calls are NOT priced, and say so."""
    n = int(body["total_lessons"])
    lesson = vj.estimate(class_lesson_body(body), images=images)
    if lesson.low is None or lesson.high is None:
        raise vj.PricingUnavailable(f"a lesson at {LESSON_TIER} has no priced band: {lesson.text}")
    quizzes = class_quiz_calls(body)
    llm_lo, llm_at_max, llm_hi = class_llm_usd(quizzes)
    lo, hi = llm_lo + n * lesson.low, llm_hi + n * lesson.high
    text = (f"unknown = ~{vj._span(lo, hi)} priced: the syllabus and {quizzes} quiz calls (one per lesson and a "
            f"cumulative one) ~{vj._span(llm_lo, llm_hi)} + {n} lesson episode(s) at {LESSON_TIER} "
            f"~{vj._span(n * lesson.low, n * lesson.high)} (each {lesson.text}) + NOT PRICED: {COVER_CALLS}")
    corporate = ([f"a corporate lesson the syllabus marks to dramatize runs as a corporate_training drama: it is "
                  f"priced as any lesson at {LESSON_TIER}, because no band here is measured per format"]
                 if body.get("audience_type") == CORPORATE_AUDIENCE else [])
    detail = corporate + [
        f"lessons: the class door stores no tier, so each lesson job names none and the api runs it at {LESSON_TIER}",
        f"the syllabus and quiz calls: gpt-4o, the model each service's failover chain leads with. The low end is "
        f"their medians in the private backup of the classes deleted on 2026-11-08 ({SYLLABUS_CALL.n} syllabus "
        f"calls, median {vj._usd(SYLLABUS_CALL.median_usd)} and max {vj._usd(SYLLABUS_CALL.max_usd)}; "
        f"{QUIZ_CALL.n} quiz calls, median {vj._usd(QUIZ_CALL.median_usd)} and max {vj._usd(QUIZ_CALL.max_usd)}), "
        f"{vj._usd(llm_at_max)} at their maxima. The high end is every output at the code's {CLASS_CALL_MAX_TOKENS}"
        "-token cap, with the input at those maxima",
        COVER_DETAIL,
    ] + list(lesson.detail)
    return vj.Estimate(text=text, low=None, high=None, detail=detail)


def class_ack_decision(body: Dict[str, Any]) -> Tuple[bool, str]:
    """:func:`verification_job.ack_decision` of one lesson job, and :data:`UNPRICED_REASON` for the LLM calls."""
    _, why = vj.ack_decision(class_lesson_body(body))
    return True, "".join(f"{r} " for r in why.split() + [UNPRICED_REASON])


# ---------------------------------------------------------------------------------------------
# A writeup: one format, the smallest, run by its generate trigger
# ---------------------------------------------------------------------------------------------

#: The format with the smallest target: 250 words (course-workers ``writeup_generate/worker.py`` FORMAT_CONFIGS).
#: ``CreateWriteupRequest.formats_requested`` takes at least one; every format is its own paid generate call.
WRITEUP_FORMAT = "linkedin_post"
#: The formats ``--writeup-format`` takes, each with its target words in FORMAT_CONFIGS: the smallest, and the cheat
#: sheet the prompt eval set needs. Both are under the 1500 words of the measured writeup the high end is priced from,
#: so a format is added here only with that bound checked.
WRITEUP_TARGET_WORDS = {"linkedin_post": 250, "cheat_sheet": 700}

WRITEUP_DOORS = Doors(noun="writeup", create="/v1/writeups", id_key="writeup_id", read="/v1/writeups/{id}",
                      trigger="/v1/writeups/{id}/generate", started="writeup generation started")

#: The tier a writeup runs at. ``CreateWriteupRequest`` has no ``quality_tier``, so ``/generate`` reads none off the
#: doc and publishes none, and the course-workers stages resolve an absent tier to medium (``tier_models``).
WRITEUP_TIER = "medium"

#: What a writeup's research and generate calls are booked at, in $. course-workers books every writeup token at the
#: model's INPUT rate (``calculate_llm_cost`` given no output count), so a booked figure is a floor of the bill, and
#: at most ``GPT_4O_USD_PER_MILLION[1] / [0]`` (4x) below it. The median is over the 47 writeups in the private backup
#: of the writeups deleted on 2026-11-08 that record a booked cost (of 58; the most was $0.036). The planner-v2 figure
#: is the one MEASURED writeup of that arm, a medium blog_post of 1500 words (kitesforu-course-workers COST_CHANGELOG
#: 2026-07-27, against $0.0139 on the single-shot arm). Which arm a format takes is the serving worker's flags and
#: the format's writing profile. The single-shot arm's craft pass, one gpt-4o call of at most 6,000 output tokens, is
#: booked by none of them (``craft_pass.py`` discards its usage), so it is in no figure here.
WRITEUP_BOOKED_MEDIAN_USD = 0.00836
WRITEUP_PLANNER_V2_BOOKED_USD = 0.0360


def build_writeup_body(*, topic: str, fmt: str = "") -> Dict[str, Any]:
    """The ``POST /v1/writeups`` body: the topic and one format, both declared ``CreateWriteupRequest`` fields."""
    fmt = fmt or WRITEUP_FORMAT
    if fmt not in WRITEUP_TARGET_WORDS:
        raise ValueError(f"--writeup-format must be one of {', '.join(WRITEUP_TARGET_WORDS)}, got {fmt!r}")
    return {"topic": topic, "formats_requested": [fmt]}


def writeup_estimate(body: Dict[str, Any]) -> vj.Estimate:
    """Research and one format's generate, from the booked writeups: the median booked cost, up to the planner-v2
    writeup's tokens all billed at gpt-4o's output rate. The cover's calls are NOT priced, and say so."""
    formats = list(body.get("formats_requested") or [])
    rate_in, rate_out = GPT_4O_USD_PER_MILLION
    lo, hi = WRITEUP_BOOKED_MEDIAN_USD, WRITEUP_PLANNER_V2_BOOKED_USD * rate_out / rate_in
    text = (f"unknown = ~{vj._span(lo, hi)} priced: research (1 LLM call) + generate ({len(formats)} format(s): "
            f"{', '.join(formats)}) at {WRITEUP_TIER} + NOT PRICED: {COVER_CALLS}, and the craft pass")
    detail = [
        f"tier: the writeup door stores none, so its stages run at {WRITEUP_TIER}",
        f"research + generate: the low end is the median booked cost of the 47 writeups in the private backup of the "
        f"writeups deleted on 2026-11-08 that record one (max $0.036). The high end is the one MEASURED planner-v2 "
        f"writeup (kitesforu-course-workers COST_CHANGELOG 2026-07-27: a medium blog_post of 1500 words, "
        f"{vj._usd(WRITEUP_PLANNER_V2_BOOKED_USD)} booked, $0.0139 on the single-shot arm) with every token billed at "
        f"gpt-4o's output rate: course-workers books every writeup token at the input rate. "
        + "; ".join(f"{f} targets {WRITEUP_TARGET_WORDS[f]} words" for f in formats),
        COVER_DETAIL,
        "not priced: the single-shot arm's craft pass, 1 gpt-4o call of at most 6,000 output tokens (about $0.06 at "
        "that cap), which course-workers books none of",
    ]
    return vj.Estimate(text=text, low=None, high=None, detail=detail)


# ---------------------------------------------------------------------------------------------
# An interview-prep course: one POST that creates the course and starts its curriculum
# ---------------------------------------------------------------------------------------------

#: ``POST /v1/interview-prep`` takes ``CreateInterviewPrepRequest``, a model local to kitesforu-api
#: (``routes/interview_prep/crud.py``) that drops an undeclared key without an error. It is behind the creation gate,
#: creates the course through the course service and starts its curriculum generation itself, so there is no trigger:
#: a failure of either is its 500. The course is read back on ``GET /v1/courses/{id}``.
INTERVIEW_PREP_DOORS = Doors(noun="interview-prep course", create="/v1/interview-prep", id_key="course_id",
                             read="/v1/courses/{id}")

#: The model's bounds: ``total_episodes`` is ``Field(ge=3, le=15)``, so the smallest course it accepts has 3 episodes,
#: and ``episode_duration_min`` is ``Field(ge=0.167, le=30.0)``.
INTERVIEW_PREP_EPISODES = (3, 15)
INTERVIEW_PREP_DURATION_MAX = 30.0
#: Its caps on the texts this body sends.
INTERVIEW_PREP_CAPS = {"candidate_text": 50000, "target_text": 10000, "target_role": 200}

#: A synthetic person and a synthetic job, so a run built from the defaults sends no real resume. ``--target-role``,
#: ``--resume-file`` and ``--job-description-file`` replace them. The body uses the model's own names, the ones the
#: interview-prep form sends (``candidate_text``, ``target_text``); ``resume_text`` and ``job_description_text`` are
#: its older aliases, which it copies into those two.
DEFAULT_TARGET_ROLE = "Junior data analyst"
DEFAULT_RESUME = ("SYNTHETIC RESUME (not a real person). Office coordinator, 4 years, at a regional logistics firm. "
                  "Kept the weekly shipment tracker in spreadsheets and trained 5 new staff on it. Completed an online "
                  "SQL course. Skills: spreadsheets, basic SQL, scheduling.")
DEFAULT_JOB_DESCRIPTION = ("SYNTHETIC JOB DESCRIPTION. Junior Data Analyst at a mid-size company. Write SQL queries, "
                           "build weekly reports and explain trends to managers.")

#: The door builds its ``CreateCourseRequest`` with no tier, so the course doc stores none and each episode runs at
#: medium, the course mode's ``COURSE_TIER_WHEN_UNSTORED``.
INTERVIEW_PREP_EPISODE_TIER = vj.COURSE_TIER_WHEN_UNSTORED
INTERVIEW_PREP_UNPRICED = ("the interview-prep context (the resume, the job description and the api's instructions) "
                           "in the curriculum prompt and in each episode's prompts")


def read_text_flag(flag: str, path: str, default: str) -> str:
    """The text of the file a flag names, or ``default`` when the flag is not given. A file that cannot be read, or
    holds only spaces, is a refusal: a course built from nothing is not the one asked for."""
    if not path:
        return default
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read().strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{flag} {path!r} cannot be read: {exc}") from exc
    if not text:
        raise ValueError(f"{flag} {path!r} holds no text")
    return text


def build_interview_prep_body(*, duration: str, episodes: str = "", target_role: str = "", resume_file: str = "",
                              job_description_file: str = "") -> Dict[str, Any]:
    """The ``POST /v1/interview-prep`` body: the resume, the job description, the role, the episode count and length.
    Every key is a declared ``CreateInterviewPrepRequest`` field."""
    low, high = INTERVIEW_PREP_EPISODES
    minutes = float(duration)
    if minutes > INTERVIEW_PREP_DURATION_MAX:
        raise ValueError(f"--duration must be at most {INTERVIEW_PREP_DURATION_MAX:g} minutes, the bound "
                         f"POST /v1/interview-prep accepts, got {minutes:g}")
    body: Dict[str, Any] = {
        "candidate_text": read_text_flag("--resume-file", resume_file, DEFAULT_RESUME),
        "target_text": read_text_flag("--job-description-file", job_description_file, DEFAULT_JOB_DESCRIPTION),
        "target_role": target_role or DEFAULT_TARGET_ROLE,
        "total_episodes": (vj.count_in_range("--episodes", episodes, low, high, door="POST /v1/interview-prep")
                           if episodes else low),
        "episode_duration_min": minutes,
    }
    for key, cap in INTERVIEW_PREP_CAPS.items():
        if len(body[key]) > cap:
            raise ValueError(f"the {key} holds {len(body[key])} characters, and POST /v1/interview-prep takes at most "
                             f"{cap}")
    return body


def interview_prep_course(body: Dict[str, Any]) -> Dict[str, Any]:
    """The course the door creates, in the keys :func:`verification_job.course_estimate` and
    :func:`verification_job.course_ack_decision` read."""
    return {"total_episodes": body["total_episodes"], "episode_duration_min": body["episode_duration_min"],
            "quality_tier": INTERVIEW_PREP_EPISODE_TIER}


def interview_prep_estimate(body: Dict[str, Any], *, images: Optional[vj.ImageQuote]) -> vj.Estimate:
    """Priced as the course it creates: the curriculum call and every episode at medium with the paid stills a real
    owner's episode may buy. The interview-prep context those calls also read is NOT priced, and says so."""
    course = vj.course_estimate(interview_prep_course(body), images=images)
    texts = sum(len(body[k].encode("utf-8")) for k in ("candidate_text", "target_text", "target_role"))
    text = (f"unknown = ~{vj._span(float(course.low), float(course.high))} priced as a course of "
            f"{body['total_episodes']} episode(s) at {INTERVIEW_PREP_EPISODE_TIER} ({course.text}) + NOT PRICED: "
            f"{INTERVIEW_PREP_UNPRICED}")
    detail = [
        f"episodes: the interview-prep door builds its course request with no tier, so each episode runs at "
        f"{INTERVIEW_PREP_EPISODE_TIER}",
        f"not priced: {INTERVIEW_PREP_UNPRICED} ({texts} bytes of resume, job description and role, plus the api's "
        "instructions). The curriculum band is measured over recorded courses, not over this context",
    ] + list(course.detail)
    return vj.Estimate(text=text, low=None, high=None, detail=detail)


def interview_prep_ack_decision(body: Dict[str, Any]) -> Tuple[bool, str]:
    """:func:`verification_job.course_ack_decision` of the course it creates, and :data:`UNPRICED_REASON`."""
    _, why = vj.course_ack_decision(interview_prep_course(body))
    return True, "".join(f"{r} " for r in why.split() + [UNPRICED_REASON])


# ---------------------------------------------------------------------------------------------
# The two exports: compute over what a course or class already holds
# ---------------------------------------------------------------------------------------------

#: The course or class an export acts on is one path segment that is not a flag, matched whole: a trailing newline is
#: not part of an id. Anything else would change the route the POST reaches.
TARGET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def export_doors(course_id: str) -> Doors:
    route = f"/v1/courses/{course_id}/continuous-video"
    return Doors(noun="video export", create=route, id_key="export_id", read=route)


def export_estimate() -> vj.Estimate:
    text = ("unknown = compute only, NOT PRICED: the media-concat worker stitches the course's lesson masters "
            "(ffmpeg on Cloud Run); it calls no paid provider and charges no credits")
    detail = [
        "not priced: this script carries no Cloud Run rate. The two exports on record took 23 s (2 lessons, stream "
        "copy) and 968 s (6 lessons, re-encode) of wall time (read-only Firestore, 2026-11-07, 2 of 237 courses)",
        "the api refuses it with 409 not_enough_ready unless 2 or more of the course's lessons have a video master: "
        "a --course at the 10 s default is expected to render none (a 10 s run authors no blueprint, so its visuals "
        "skip); expected from the code, not observed on a course",
    ]
    return vj.Estimate(text=text, low=None, high=None, detail=detail)


def scorm_doors(class_id: str) -> Doors:
    return Doors(noun="SCORM package", create=f"/v1/classes/{class_id}/export/scorm", id_key="package_id",
                 read="/v1/scorm/packages/{id}")


def scorm_estimate() -> vj.Estimate:
    text = ("unknown = compute only, NOT PRICED: the lms-export worker zips what the class already holds into a SCORM "
            "package; it calls no paid provider (kitesforu-lms needs only GCP clients and lxml)")
    detail = [
        "not priced: this script carries no Cloud Run rate. The api charges the owner a flat credit fee for it, "
        "refunded when the worker fails",
        "the api refuses it (400, nothing charged) unless the class is completed or partial: run it on a --class that "
        "has finished",
    ]
    return vj.Estimate(text=text, low=None, high=None, detail=detail)


# ---------------------------------------------------------------------------------------------
# The plan: body, doors, estimate and ACK decision, from the bytes sent
# ---------------------------------------------------------------------------------------------

def plan(flow: str, *, topic: str, duration: str, style: str, language: str, target_id: str,
         workers_src: str, catalog_label: str, subject: str = "", corporate: bool = False,
         corporate_settings: Optional[Dict[str, str]] = None, writeup_format: str = "", episodes: str = "",
         target_role: str = "", resume_file: str = "", job_description_file: str = "") -> Dict[str, Any]:
    """The flow's plan in the shape ``verification_job.py plan`` emits, plus its doors. As there, the estimate and
    the ACK decision read the serialized payload, the same string curl sends, never the dict it came from."""
    if flow in _FIRST_STAGE:
        refuse_a_topic_the_worker_refuses(flow, topic)
    if flow == "class":
        payload = json.dumps(build_class_body(topic=topic, duration=duration, style=style, language=language,
                                              subject=subject, corporate=corporate,
                                              corporate_settings=corporate_settings))
        sent = json.loads(payload)
        est = class_estimate(sent, images=vj.episode_stills_quote(workers_src))
        needs_ack, reason = class_ack_decision(sent)
        doors = CLASS_DOORS
        summary = (f"{'a corporate class: ' if corporate else ''}{sent['total_lessons']} audio lessons x "
                   f"{sent['lesson_duration_min']:g}min at {LESSON_TIER}, {class_quiz_calls(sent)} quizzes")
    elif flow == "writeup":
        payload = json.dumps(build_writeup_body(topic=topic, fmt=writeup_format))
        sent = json.loads(payload)
        est = writeup_estimate(sent)
        needs_ack, reason = True, f"tier={WRITEUP_TIER} {UNPRICED_REASON} "
        doors = WRITEUP_DOORS
        summary = f"{len(sent['formats_requested'])} format ({', '.join(sent['formats_requested'])}) at {WRITEUP_TIER}"
    elif flow == "interview-prep":
        payload = json.dumps(build_interview_prep_body(duration=duration, episodes=episodes, target_role=target_role,
                                                       resume_file=resume_file,
                                                       job_description_file=job_description_file))
        sent = json.loads(payload)
        est = interview_prep_estimate(sent, images=vj.episode_stills_quote(workers_src))
        needs_ack, reason = interview_prep_ack_decision(sent)
        doors = INTERVIEW_PREP_DOORS
        summary = (f"{sent['total_episodes']} episodes x {sent['episode_duration_min']:g}min at "
                   f"{INTERVIEW_PREP_EPISODE_TIER} for the role {sent['target_role']!r}, from a "
                   f"{len(sent['candidate_text'])}-character resume and a {len(sent['target_text'])}-character job "
                   "description")
    elif flow in ("video-export", "scorm-export"):
        what = "course" if flow == "video-export" else "class"
        if not TARGET_ID.fullmatch(target_id or ""):
            raise ValueError(f"--{'course-video-export' if what == 'course' else 'scorm-export'} takes a {what} id "
                             f"(letters, digits, _ and -), got {target_id!r}")
        needs_ack, reason = True, f"{UNPRICED_REASON} "
        if flow == "video-export":
            payload = ""   # the route declares no body
            est, doors = export_estimate(), export_doors(target_id)
            summary = f"one video stitched from course {target_id}'s lesson masters"
        else:
            payload = "{}"   # ExportScormRequest's defaults
            est, doors = scorm_estimate(), scorm_doors(target_id)
            summary = f"class {target_id} as a SCORM package"
    else:
        raise ValueError(f"no flow {flow!r}: one of {', '.join(FLOWS)}")
    detail = list(est.detail)
    if flow in ("class", "interview-prep") and catalog_label:
        detail.insert(0, f"priced from {catalog_label}")
    return {"payload": payload, "est": est.text, "est_low": est.low, "est_high": est.high, "est_detail": detail,
            "needs_ack": needs_ack, "ack_reason": reason, "warnings": [], "summary": summary, "noun": doors.noun,
            "create_path": doors.create, "id_key": doors.id_key, "trigger_path": doors.trigger,
            "started": doors.started, "read_path": doors.read}


# ---------------------------------------------------------------------------------------------
# The read-back: what the api stored against what was sent
# ---------------------------------------------------------------------------------------------

class UnreadableSnapshot(ValueError):
    """The read is not the flow's stored doc: an error page, an auth failure, an empty transport."""


#: What the class body sets, compared one by one with ``GET /v1/classes/{id}``: the class's own fields, and its
#: ``settings.*``.
_CLASS_FIELDS = ("topic", "subject", "grade_level")
_CLASS_SETTINGS = ("total_lessons", "lesson_duration_min", "questions_per_lesson", "generation_mode", "style",
                   "language", "audience_type")
#: What the interview-prep body sets that ``GET /v1/courses/{id}`` echoes in its ``settings``.
_INTERVIEW_PREP_SETTINGS = ("total_episodes", "episode_duration_min")


def _differs(label: str, want: Any, got: Any) -> List[str]:
    return [] if want == got else [f"{label}: sent {json.dumps(want)}, stored {json.dumps(got)}"]


def check_stored(flow: str, sent: Dict[str, Any], snapshot: Any, *, created_id: str,
                 target_id: str = "") -> List[str]:
    """Every way the stored request differs from the one sent. ``[]`` means it stored what was sent. The trigger's
    reply said generation started, so a class or writeup still stored as a draft is a difference too, and so is an
    export whose stored id is not the one the POST answered with, or a package of another class."""
    if not isinstance(snapshot, dict):
        raise UnreadableSnapshot("the read is not a JSON object")
    out: List[str] = []
    if flow == "class":
        if snapshot.get("class_id") != created_id or not isinstance(snapshot.get("settings"), dict):
            raise UnreadableSnapshot("the read carries no settings for this class")
        for key in _CLASS_FIELDS:
            out += _differs(key, sent[key], snapshot.get(key))
        for key in _CLASS_SETTINGS + tuple(key for key, _ in CORPORATE_FIELDS.values() if key in sent):
            out += _differs(f"settings.{key}", sent[key], snapshot["settings"].get(key))
        if snapshot.get("status") == "draft":
            out.append("status: the trigger said curriculum generation started, and the class is stored as draft")
    elif flow == "writeup":
        if snapshot.get("writeup_id") != created_id:
            raise UnreadableSnapshot("the read is not this writeup")
        out += _differs("topic", sent["topic"], snapshot.get("topic"))
        out += _differs("formats_requested", sent["formats_requested"], snapshot.get("formats_requested"))
        if snapshot.get("status") == "draft":
            out.append("status: the trigger said writeup generation started, and the writeup is stored as draft")
    elif flow == "interview-prep":
        # The course model echoes the settings, and a topic the door builds from the role ("Interview Prep: <role> at
        # <company>"). It keeps no resume or job description, and a course may read draft until its worker runs.
        if snapshot.get("course_id") != created_id or not isinstance(snapshot.get("settings"), dict):
            raise UnreadableSnapshot("the read carries no settings for this course")
        for key in _INTERVIEW_PREP_SETTINGS:
            out += _differs(f"settings.{key}", sent[key], snapshot["settings"].get(key))
        if sent["target_role"] not in str(snapshot.get("topic") or ""):
            out.append(f"topic: sent the role {json.dumps(sent['target_role'])}, stored the topic "
                       f"{json.dumps(snapshot.get('topic'))}")
    elif flow == "video-export":
        if "status" not in snapshot:
            raise UnreadableSnapshot("the read carries no export status")
        out += _differs("export_id", created_id, snapshot.get("export_id"))
        if snapshot.get("status") == "absent":
            out.append("status: the POST queued an export, and the course reports none")
    elif flow == "scorm-export":
        if snapshot.get("package_id") != created_id:
            raise UnreadableSnapshot("the read is not this package")
        out += _differs("class_id", target_id, snapshot.get("class_id"))
        out += _differs("direction", "export", snapshot.get("direction"))
    else:
        raise ValueError(f"no flow {flow!r}: one of {', '.join(FLOWS)}")
    return out


# ---------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="body + doors + estimate + ACK decision, as one JSON object")
    p.add_argument("--flow", required=True, choices=FLOWS)
    for name in ("--topic", "--duration", "--style", "--language"):
        p.add_argument(name, required=True)
    p.add_argument("--target-id", default="", help="the course or class an export acts on")
    p.add_argument("--workers-src", default="")
    p.add_argument("--catalog-label", default="")
    # Each empty or false by default: the flow's smallest request. Only the flow that carries a flag reads it; the shell
    # refuses a flag on any other run.
    p.add_argument("--subject", default="")
    p.add_argument("--corporate", default="false", choices=("true", "false"))
    for flag in CORPORATE_FIELDS:
        p.add_argument(flag, default="")
    for name in ("--writeup-format", "--episodes", "--target-role", "--resume-file", "--job-description-file"):
        p.add_argument(name, default="")
    c = sub.add_parser("check-stored", help="every way the stored request differs from the one sent, one per line")
    c.add_argument("--flow", required=True, choices=FLOWS)
    c.add_argument("--requested", required=True, help="the exact body POSTed first ('' when none was)")
    c.add_argument("--created-id", required=True, help="the id the create's reply named")
    c.add_argument("--target-id", default="", help="the course or class an export acts on")
    c.add_argument("--snapshot", required=True, help="the read-back GET's JSON, or - for stdin")
    args = ap.parse_args(argv)
    if args.cmd == "plan":
        try:
            out = plan(args.flow, topic=args.topic, duration=args.duration, style=args.style,
                       language=args.language, target_id=args.target_id, workers_src=args.workers_src,
                       catalog_label=args.catalog_label, subject=args.subject, corporate=args.corporate == "true",
                       corporate_settings={flag: getattr(args, key) for flag, (key, _) in CORPORATE_FIELDS.items()},
                       writeup_format=args.writeup_format, episodes=args.episodes, target_role=args.target_role,
                       resume_file=args.resume_file, job_description_file=args.job_description_file)
        except (vj.PricingUnavailable, ValueError) as exc:
            print(f"cannot plan this {args.flow}: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(out))
        return 0
    try:
        lines = check_stored(args.flow, json.loads(args.requested) if args.requested else {},
                             vj._read_snapshot(args.snapshot), created_id=args.created_id,
                             target_id=args.target_id)
    except UnreadableSnapshot as exc:
        print(f"the read-back is unreadable: {exc}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
