#!/usr/bin/env python3
"""Every flow the verification job creates beside a podcast or a course, from its request to its read-back.

``create_verification_job.sh --class``, ``--writeup``, ``--course-video-export <course_id>`` and
``--scorm-export <class_id>`` each make the smallest request their api door accepts. Per flow, this module owns the
body, the :class:`Doors` it is POSTed to and read back on, the estimate and the ACK decision computed from the
serialized body, and the comparison of what the api stored with what was sent. The shell owns the arguments, auth,
the POSTs and the exit codes, as it does for a podcast and a course. Two commands:

``plan``          the body, its doors, its estimate and its ACK decision, as one JSON object;
``check-stored``  every way the stored request differs from the one sent, one per line.

THE FOUR DOORS (kitesforu-api origin/main, kitesforu-schemas 2.86.0, the version the api locks)
----------------------------------------------------------------------------------------------
* **A class** is two POSTs. ``POST /v1/classes`` (``CreateClassRequest``) writes a $0 draft and is not behind the
  creation gate; ``POST /v1/classes/{id}/curriculum/generate`` (``services/classes/generation.py``
  ``start_curriculum_generation``) is gated and publishes class-initiate. In ``autopilot``, the default this body
  pins, the syllabus worker publishes class-orchestrate itself once the curriculum is saved (kitesforu-course-workers
  ``class_syllabus/worker.py``), so that one trigger runs the whole class: ``POST /v1/classes/{id}/generate`` would
  start the lessons a second time.
* **A writeup** is two POSTs. ``POST /v1/writeups`` (``CreateWriteupRequest``) writes a $0 draft;
  ``POST /v1/writeups/{id}/generate`` charges and publishes writeup-research.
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

FLOWS = ("class", "writeup", "video-export", "scorm-export")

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


@dataclass(frozen=True)
class LlmRates:
    """One model and its $ per 1M input and output tokens, as kitesforu-course-workers ``common/pricing.py`` prices
    it: the input rate from the model's ``model_catalog.csv`` LLM row, else ``_LLM_INPUT_FALLBACK_PER_MILLION``, else
    the $0.25 floor; the output rate from ``_LLM_OUTPUT_PER_MILLION``, else 4x the input rate."""
    model: str
    usd_in_per_million: float
    usd_out_per_million: float

    def usd(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.usd_in_per_million + output_tokens * self.usd_out_per_million) / 1_000_000

    def floor_usd_of(self, billed_usd: float, billed_on: "LlmRates") -> float:
        """The least the tokens that cost ``billed_usd`` on ``billed_on`` cost at these rates, whatever their unknown
        split between input and output: each token costs at least the smaller of the two rate ratios as much."""
        return billed_usd * min(self.usd_in_per_million / billed_on.usd_in_per_million,
                                self.usd_out_per_million / billed_on.usd_out_per_million)


#: The model every class and writeup call measured below was served by, at the rates its $ was computed at: gpt-4o's
#: list price, $2.50 in and $10.00 out per 1M tokens. No call priced here sends it any more.
MEASURED_ON = LlmRates("gpt-4o", 2.50, 10.00)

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
CLASS_SUBJECT = "General"
#: A K-12 class must name its grade. ``CreateClassRequest`` defaults ``grade_level`` to "" and ``audience_type`` to
#: k12, and the api stores that class and starts it, but course-workers' class initiator refuses it ("grade_level is
#: required for K-12 classes", ``validate_input``), so the class would sit in syllabus_generation with nothing running.
#: Grade 5 is one of the grades the K-12 form offers (kitesforu-frontend ``hooks/useClassForm.ts`` GRADE_LEVELS).
CLASS_AUDIENCE = "k12"
CLASS_GRADE_LEVEL = "Grade 5"

CLASS_DOORS = Doors(noun="class", create="/v1/classes", id_key="class_id", read="/v1/classes/{id}",
                    trigger="/v1/classes/{id}/curriculum/generate", started="curriculum generation started")

#: The tier every lesson runs at. ``CreateClassRequest`` has no ``quality_tier``, so the class doc stores none, the
#: orchestrator creates each lesson job naming none (course-workers ``class_orchestrator/worker.py``), and
#: ``podcast_services.create_job`` stores and runs a job that names none at medium: the course mode's
#: ``COURSE_TIER_WHEN_UNSTORED``, the same fact.
LESSON_TIER = vj.COURSE_TIER_WHEN_UNSTORED

#: Each class LLM call's answer budget: ``max_tokens`` on the syllabus call (course-workers ``class_syllabus``) and
#: on each quiz call (``class_orchestrator/quiz_generator.py``).
SYLLABUS_MAX_TOKENS, QUIZ_MAX_TOKENS = 12000, 4000
#: The model both calls send, at course-workers' rates: each file's ``DEFAULT_LLM_MODEL``, which an ``LLM_MODEL`` env
#: would replace and no class service sets. It is the only model a call sends with ``ENABLE_CW_PROVIDER_AGNOSTIC``
#: off, and the head of the call's failover chain with it on.
CLASS_CALL_RATES = LlmRates("gpt-5.6-luna", 0.20, 1.20)
#: The output caps of the requests one class call can send on that model, a reasoning model: course-workers' request
#: seam (``common/openai_request_shape.py``) asks for ``max_completion_tokens`` at twice the answer budget, and asks
#: once more at twice that when the model answers nothing. Both requests carry the prompt and both are billed.
SYLLABUS_SENT_CAPS, QUIZ_SENT_CAPS = (24000, 48000), (8000, 16000)


@dataclass(frozen=True)
class MeasuredCall:
    """One kind of class LLM call in the private backup of the classes deleted on 2026-11-08 (read-only, aggregates
    only): how many record their token counts, every one served by :data:`MEASURED_ON`, and $ per call at its rates."""
    n: int
    median_usd: float
    max_usd: float
    max_input_tokens: int


#: 14 of the backup's 50 classes record their syllabus call, and all 131 quiz docs their quiz call.
SYLLABUS_CALL = MeasuredCall(n=14, median_usd=0.00937, max_usd=0.01698, max_input_tokens=939)
QUIZ_CALL = MeasuredCall(n=131, median_usd=0.01260, max_usd=0.02497, max_input_tokens=1552)


def capped_call_usd(input_tokens: int, sent_caps: Tuple[int, ...]) -> float:
    """One class call at :data:`CLASS_CALL_RATES` with every request it can send at its cap, each carrying the
    prompt. The code caps no input, so the caller names it."""
    return sum(CLASS_CALL_RATES.usd(input_tokens, cap) for cap in sent_caps)


def class_llm_usd(quizzes: int) -> Tuple[float, float]:
    """The syllabus call and ``quizzes`` quiz calls, as ``(low, high)``: the measured medians' tokens at the least
    they cost at :data:`CLASS_CALL_RATES`, and every call at its caps with the input at the measured maximum."""
    return (CLASS_CALL_RATES.floor_usd_of(SYLLABUS_CALL.median_usd + quizzes * QUIZ_CALL.median_usd, MEASURED_ON),
            capped_call_usd(SYLLABUS_CALL.max_input_tokens, SYLLABUS_SENT_CAPS)
            + quizzes * capped_call_usd(QUIZ_CALL.max_input_tokens, QUIZ_SENT_CAPS))


def build_class_body(*, topic: str, duration: str, style: str, language: str) -> Dict[str, Any]:
    """The ``POST /v1/classes`` body. Every key is a declared ``CreateClassRequest`` field: the model drops an
    undeclared key without an error."""
    return {
        "topic": topic,
        "subject": CLASS_SUBJECT,
        "grade_level": CLASS_GRADE_LEVEL,
        "total_lessons": CLASS_LESSONS,
        "lesson_duration_min": float(duration),
        "questions_per_lesson": CLASS_QUESTIONS_PER_LESSON,
        "style": style,
        "language": language,
        "generation_mode": "autopilot",
        "audience_type": CLASS_AUDIENCE,
    }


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
    llm_lo, llm_hi = class_llm_usd(quizzes)
    lo, hi = llm_lo + n * lesson.low, llm_hi + n * lesson.high
    text = (f"unknown = ~{vj._span(lo, hi)} priced: the syllabus and {quizzes} quiz calls (one per lesson and a "
            f"cumulative one) ~{vj._span(llm_lo, llm_hi)} + {n} lesson episode(s) at {LESSON_TIER} "
            f"~{vj._span(n * lesson.low, n * lesson.high)} (each {lesson.text}) + NOT PRICED: {COVER_CALLS}")
    rates = CLASS_CALL_RATES
    detail = [
        f"lessons: the class door stores no tier, so each lesson job names none and the api runs it at {LESSON_TIER}",
        f"the syllabus and quiz calls: {rates.model}, each stage's default model and the head of its failover chain, "
        f"at ${rates.usd_in_per_million:.2f} in and ${rates.usd_out_per_million:.2f} out per 1M tokens. The low end "
        f"is their medians in the private backup of the classes deleted on 2026-11-08, all {MEASURED_ON.model} calls "
        f"({SYLLABUS_CALL.n} syllabus calls, median {vj._usd(SYLLABUS_CALL.median_usd)} and max "
        f"{vj._usd(SYLLABUS_CALL.max_usd)}; {QUIZ_CALL.n} quiz calls, median {vj._usd(QUIZ_CALL.median_usd)} and max "
        f"{vj._usd(QUIZ_CALL.max_usd)}), at the least their tokens cost on {rates.model} "
        f"({rates.floor_usd_of(1.0, MEASURED_ON):.2f}x their price; its reasoning tokens only add). The high end is "
        f"every request a call can send at its output cap (the syllabus {SYLLABUS_SENT_CAPS[0]}, then "
        f"{SYLLABUS_SENT_CAPS[-1]} on the one retry after an empty answer; a quiz {QUIZ_SENT_CAPS[0]}, then "
        f"{QUIZ_SENT_CAPS[-1]}), each with the input at those maxima",
        f"not priced: a failover attempt. With ENABLE_CW_PROVIDER_AGNOSTIC on, a call whose {rates.model} attempt "
        "errors or fails its contract goes on to the next credentialed provider's model, and every attempt that "
        "answered is billed",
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

WRITEUP_DOORS = Doors(noun="writeup", create="/v1/writeups", id_key="writeup_id", read="/v1/writeups/{id}",
                      trigger="/v1/writeups/{id}/generate", started="writeup generation started")

#: The tier a writeup runs at. ``CreateWriteupRequest`` has no ``quality_tier``, so ``/generate`` reads none off the
#: doc and publishes none, and the course-workers stages resolve an absent tier to medium (``tier_models``).
WRITEUP_TIER = "medium"

#: The model a writeup's research and generate stages send, at course-workers' rates: the ``LLM_MODEL`` default in
#: ``writeup_research/worker.py`` and ``writeup_generate/worker.py``, which no writeup service sets, and the head of
#: each stage's failover chain. The craft pass sends the generate stage's.
WRITEUP_CALL_RATES = LlmRates("gpt-5.6-luna", 0.20, 1.20)
#: The craft pass's answer budget (``craft_pass.apply_craft_pass``: ``max_tokens=6000``) and the output cap of each
#: request it can send on that model: twice the budget, and twice that again on the one retry after an empty answer.
CRAFT_PASS_MAX_TOKENS = 6000
CRAFT_PASS_SENT_CAPS = (12000, 24000)
#: The research and drafting calls' answer budgets and the output cap of each request the request seam sends for them
#: on that model: twice the budget, then twice that again on the one retry after an empty answer. The high end prices
#: these caps, output only.
WRITEUP_RESEARCH_MAX_TOKENS, WRITEUP_RESEARCH_SENT_CAPS = 4000, (8000, 16000)
WRITEUP_DRAFTING_MAX_TOKENS, WRITEUP_DRAFTING_SENT_CAPS = 6000, (12000, 24000)

#: What a writeup's research and generate calls were booked at, in $, all on :data:`MEASURED_ON`. course-workers then
#: booked every writeup token at the model's INPUT rate (``calculate_llm_cost`` given no output count; it books output
#: at the output rate since), so a booked figure over that input rate is the writeup's tokens. The median is over the
#: 47 writeups in the private backup of the writeups deleted on 2026-11-08 that record a booked cost (of 58; the most
#: was $0.036). The planner-v2 figure is the one MEASURED writeup of that arm, a medium blog_post of 1500 words
#: (kitesforu-course-workers COST_CHANGELOG 2026-07-27, against $0.0139 on the single-shot arm). Which arm a format
#: takes is the serving worker's flags and the format's writing profile. The single-shot arm's craft pass is in none
#: of them: it was booked by none of those writeups.
WRITEUP_BOOKED_MEDIAN_USD = 0.00836
WRITEUP_PLANNER_V2_BOOKED_USD = 0.0360
#: The input rate course-workers booked a gpt-4o token at before its pricing table carried gpt-4o: the $0.25 per 1M
#: default ``pricing.get_llm_cost`` gave a model the table lacked (kitesforu-course-workers #105 added the row). The
#: backup does not record which rate booked each writeup, so a booked figure is between the tokens at the two rates.
#: The planner-v2 writeup was measured after the row existed.
MEASURED_ON_DEFAULT_USD_IN_PER_MILLION = 0.25


def booked_tokens(booked_usd: float, *, usd_in_per_million: float = MEASURED_ON.usd_in_per_million) -> int:
    """The tokens a writeup booked at ``booked_usd`` holds when every token was booked at ``usd_in_per_million``:
    :data:`MEASURED_ON`'s input rate unless given."""
    return round(booked_usd * 1_000_000 / usd_in_per_million)


def build_writeup_body(*, topic: str, writeup_format: str = "", instructions: str = "",
                       language: str = "") -> Dict[str, Any]:
    """The ``POST /v1/writeups`` body: the topic, one format, then the language and the instructions when given. With no
    language the writeup follows its topic (``CreateWriteupInALanguageRequest``)."""
    body: Dict[str, Any] = {"topic": topic, "formats_requested": [writeup_format or WRITEUP_FORMAT]}
    if language:
        body["language"] = language
    return {**body, "settings": {"custom_instructions": instructions}} if instructions else body


def writeup_estimate(body: Dict[str, Any]) -> vj.Estimate:
    """Research and one format's generate at :data:`WRITEUP_CALL_RATES`: the median booked writeup's fewest tokens all
    at the input rate, up to each call's requests at the output caps the request seam sends, output only. A failover
    attempt, the prompts at the high end, the model's reasoning tokens at the low end, the cover's calls and the craft
    pass are NOT priced, and say so."""
    formats = list(body.get("formats_requested") or [])
    rates = WRITEUP_CALL_RATES
    median_fewest = booked_tokens(WRITEUP_BOOKED_MEDIAN_USD)
    median_most = booked_tokens(WRITEUP_BOOKED_MEDIAN_USD, usd_in_per_million=MEASURED_ON_DEFAULT_USD_IN_PER_MILLION)
    planner_v2 = booked_tokens(WRITEUP_PLANNER_V2_BOOKED_USD)
    capped_output = sum(WRITEUP_RESEARCH_SENT_CAPS) + sum(WRITEUP_DRAFTING_SENT_CAPS)
    lo, hi = rates.usd(median_fewest, 0), rates.usd(0, capped_output)
    text = (f"unknown = ~{vj._span(lo, hi)} priced: research (1 LLM call) + generate ({len(formats)} format(s): "
            f"{', '.join(formats)}) at {WRITEUP_TIER} + NOT PRICED: {COVER_CALLS}, the craft pass, a failover "
            f"attempt, the prompts at the high end, and {rates.model}'s reasoning tokens at the low end")
    detail = [
        f"tier: the writeup door stores none, so its stages run at {WRITEUP_TIER}",
        f"research + generate: {rates.model}, each stage's default model and the head of its failover chain, at "
        f"${rates.usd_in_per_million:.2f} in and ${rates.usd_out_per_million:.2f} out per 1M tokens, on the tokens of "
        f"{MEASURED_ON.model} writeups, every token booked at an input rate: {MEASURED_ON.model}'s "
        f"${MEASURED_ON.usd_in_per_million:.2f}, or the ${MEASURED_ON_DEFAULT_USD_IN_PER_MILLION:.2f} default before "
        f"course-workers' pricing table carried {MEASURED_ON.model}, and the backup does not say which. The median "
        f"booked cost of the 47 writeups in the private backup of the writeups deleted on 2026-11-08 that record one "
        f"(max $0.036) is {median_fewest:,} to {median_most:,} tokens. The low end is {median_fewest:,} tokens, every "
        f"token at the input rate. The high end is each call's requests at the output caps the request seam sends "
        f"{rates.model}: research ({WRITEUP_RESEARCH_MAX_TOKENS:,} budget) at {WRITEUP_RESEARCH_SENT_CAPS[0]:,}, then "
        f"{WRITEUP_RESEARCH_SENT_CAPS[-1]:,} on the one retry after an empty answer, and drafting "
        f"({WRITEUP_DRAFTING_MAX_TOKENS:,} budget) at {WRITEUP_DRAFTING_SENT_CAPS[0]:,}, then "
        f"{WRITEUP_DRAFTING_SENT_CAPS[-1]:,}: {capped_output:,} output tokens. That covers the median's {median_most:,} "
        f"and the one MEASURED planner-v2 writeup's {planner_v2:,} (kitesforu-course-workers COST_CHANGELOG "
        f"2026-07-27: a medium blog_post of 1500 words, {vj._usd(WRITEUP_PLANNER_V2_BOOKED_USD)} booked, $0.0139 on "
        f"the single-shot arm) at the output rate. The smallest format, {WRITEUP_FORMAT}, targets 250 words",
        "not priced: a failover attempt, when a stage's reply fails its JSON check and the next provider in the chain "
        "is asked; and at the high end, the prompts the capped requests carry",
        f"not priced: {rates.model}'s reasoning tokens, billed as output, which those {MEASURED_ON.model} writeups "
        "had none of",
        COVER_DETAIL,
        f"not priced: the single-shot arm's craft pass, 1 {rates.model} call of at most {CRAFT_PASS_MAX_TOKENS:,} "
        f"answer tokens, sent as {CRAFT_PASS_SENT_CAPS[0]:,} and asked once more at {CRAFT_PASS_SENT_CAPS[-1]:,} after "
        f"an empty answer (about {vj._usd(rates.usd(0, sum(CRAFT_PASS_SENT_CAPS)))} at those caps, output only), "
        "which none of those writeups booked",
    ]
    return vj.Estimate(text=text, low=None, high=None, detail=detail)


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
         workers_src: str, catalog_label: str, writeup_format: str = "", writeup_instructions: str = "",
         writeup_language: str = "") -> Dict[str, Any]:
    """The flow's plan in the shape ``verification_job.py plan`` emits, plus its doors. As there, the estimate and
    the ACK decision read the serialized payload, the same string curl sends, never the dict it came from."""
    if flow in _FIRST_STAGE:
        refuse_a_topic_the_worker_refuses(flow, topic)
    if flow == "class":
        payload = json.dumps(build_class_body(topic=topic, duration=duration, style=style, language=language))
        sent = json.loads(payload)
        est = class_estimate(sent, images=vj.episode_stills_quote(workers_src))
        needs_ack, reason = class_ack_decision(sent)
        doors = CLASS_DOORS
        summary = (f"{sent['total_lessons']} audio lessons x {sent['lesson_duration_min']:g}min at {LESSON_TIER}, "
                   f"{class_quiz_calls(sent)} quizzes")
    elif flow == "writeup":
        payload = json.dumps(build_writeup_body(topic=topic, writeup_format=writeup_format,
                                                instructions=writeup_instructions, language=writeup_language))
        sent = json.loads(payload)
        est = writeup_estimate(sent)
        needs_ack, reason = True, f"tier={WRITEUP_TIER} {UNPRICED_REASON} "
        doors = WRITEUP_DOORS
        summary = f"{len(sent['formats_requested'])} format ({', '.join(sent['formats_requested'])}) at {WRITEUP_TIER}"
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
    if flow == "class" and catalog_label:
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
        for key in _CLASS_SETTINGS:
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
    p.add_argument("--writeup-instructions", default="", help="what the writeup's writer is told besides the topic")
    p.add_argument("--writeup-format", default="", help="a writeup's one format, when it is not the smallest")
    p.add_argument("--writeup-language", default="", help="the language a writeup is asked for in, when one is picked")
    p.add_argument("--target-id", default="", help="the course or class an export acts on")
    p.add_argument("--workers-src", default="")
    p.add_argument("--catalog-label", default="")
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
                       writeup_format=args.writeup_format, writeup_instructions=args.writeup_instructions,
                       writeup_language=args.writeup_language,
                       catalog_label=args.catalog_label)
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
