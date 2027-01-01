#!/usr/bin/env python3
"""A verification piece made the way a person makes one on the Creation Canvas: through the intake.

``create_verification_job.sh --through-intake`` runs it. A person types an idea, waits while the api reads it, reads
the brief card it writes (with at most three questions and the "what we'll tell" list), and presses Create. Every
other verification run POSTs a finished request to ``/v1/podcasts`` and skips all of that, so no persona had judged
the questions, the card or the wait. This module owns the requests of that path, their estimate and ACK decision, the
run itself, and the intake record the run leaves for the hero critics. The shell owns the arguments, the ACK gate,
auth and the wait. Three commands:

``plan``           the requests, the estimate and the ACK decision, as one JSON object ($0, no network);
``run``            the intake, then Create, writing the intake record; prints one JSON line naming what it made;
``record-finish``  adds to the record how the wait for the finished piece ended, and how long it took from Begin.

THE PATH (kitesforu-frontend origin/main 9a30b99c, kitesforu-api origin/main 8da992ad)
----------------------------------------------------------------------------------------
* The Canvas (``feature_creation_canvas_v1``, on) reads the idea with ``POST /v1/create/understand``
  (``UnderstandRequest``: ``idea``, and ``detail`` / ``product`` when the person gave them; the run sends the idea,
  and the pasted notes when there are any). The reply is an event stream: ``progress`` as each discovery pass returns, ``brief`` with the session, the
  product, the title, the brief and the settings controls with their prices, then ``material``, or an ``error``.
* The questions sit on the brief, each with a recommended option. A person who keeps every recommendation goes
  straight to Create with no ``POST /v1/create/understand/answer`` (frontend ``briefAnswer.ts``: the fold is called
  only when something changes the reading; the schemas' ``chosen_option``: skipping keeps the recommended one). The
  run is that person: it keeps every recommendation and sends no answer.
* Create is ``POST /v1/create/execute`` in the frontend's ``understood`` mode (``buildExecutePayload.ts``,
  ``briefExecute.ts``): the session id, the platforms the Canvas starts with as ``content_spec.platforms``, and only
  the settings the person touched. An untouched quality control sends no ``quality_tier``, which the api runs as
  ``medium`` (``ExecuteRequest.quality_tier``: "None=medium"; ``smart_create/quality_tier.py``
  ``DEFAULT_QUALITY_TIER``). A free account's paid-visuals seed is off, so no ``wants_visuals`` is sent.
* The api plans the piece from the brief, not from a request: its length is the brief's ``length_minutes`` (the
  person's own number when they gave one: the understanding's form pass), and its product is the brief's. Execute
  makes a short or an episode and refuses a course, class or writeup from this step (HTTP 422).

WHAT THE RUN REFUSES BEFORE CREATE (no job, nothing charged; the intake's own model calls are spent)
------------------------------------------------------------------------------------------------------
The estimate is priced at ``--duration`` minutes (the longest piece the run may make) and at the costlier of a short
and an episode, so the run will not press Create on a brief that the estimate does not describe: a length over that,
no length, a product that is not a short or an episode, or an invented story that turns its pictures on when they were
not priced (a run that needs no approval). It also stops before the intake on an owner whose free
trial is used up (``GET /v1/me/free-trial-status``, the read the Canvas makes to grey Create out), which would end in
an HTTP 402 at Create after the intake's model calls were spent.

Offline except ``run``. ``plan`` reads a local workers tree to price the paid pictures the producer may grant.
"""
from __future__ import annotations

import argparse
import codecs
import contextlib
import io
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from kitesforu_qa.event_stream import json_events  # noqa: E402
from kitesforu_qa.execute_reply import created_job_id  # noqa: E402

import verification_job as vj  # noqa: E402  (stdlib-only at import)

TRIAL_PATH = "/v1/me/free-trial-status"
UNDERSTAND_PATH = "/v1/create/understand"
ANSWER_PATH = "/v1/create/understand/answer"
EXECUTE_PATH = "/v1/create/execute"
#: The api's bound on ``UnderstandRequest.detail``, the notes a person pastes beside the idea.
NOTES_MAX_CHARS = 50_000

#: The platforms the Canvas starts with (frontend ``multiFormatPlatforms.ts`` ``DEFAULT_MULTI_FORMATS``), which an
#: untouched Create sends as ``content_spec.platforms``.
CANVAS_PLATFORMS = ("youtube",)

#: The tier an untouched quality control runs at: the api's ``DEFAULT_QUALITY_TIER``.
UNTOUCHED_TIER = "medium"

#: The qualities the control offers.
PICKED_TIERS = ("low", "medium", "high", "ultra")

#: The products ``POST /v1/create/execute`` makes from an understood session; it answers 422 for the rest.
EXECUTED_PRODUCTS = ("short", "episode")

#: The longest piece a free account may make (api ``free_tier_quota.MAX_FREE_PREVIEW_DURATION_MIN``): the length
#: ``--through-intake`` prices when ``--duration`` is not given.
FREE_PREVIEW_MIN = 0.5

#: Stands in for the session id the brief names, in the planned execute body.
SESSION_PLACEHOLDER = "<session_id from the brief>"

#: The intake's own model calls (the eight discovery passes, the brief and the material), in dollars: the mean and the
#: costliest of the 86 intakes the api logged in the 30 days to 2026-12-26, none with notes.
_INTAKE_MEAN, _INTAKE_MOST = 0.034, 0.059
#: What one character of pasted notes adds: each of the ten calls reads the notes whole. An estimate, at 4 characters a
#: token and the catalog's input prices: 50,000 characters add about $0.08.
_NOTES_USD_PER_CHAR = 0.0000016


def intake_band(notes_chars: int = 0) -> Tuple[float, float, str]:
    """The low, the high and the words of what the intake itself costs for a request with this much pasted text."""
    notes = notes_chars * _NOTES_USD_PER_CHAR
    with_notes = f", and ~${notes:.3f} for {notes_chars} characters of notes" if notes_chars else ""
    return (_INTAKE_MEAN + notes, _INTAKE_MOST + notes,
            f"intake ~${_INTAKE_MEAN + notes:.3f}-{_INTAKE_MOST + notes:.3f} (the mean and the most of 86 intakes, 30 days to "
            f"2026-12-26{with_notes})")


#: How long a read of the stream may wait for the next bytes, in seconds: the Canvas's own stall bound
#: (``understandingApi.ts`` ``STREAM_SILENCE_MS``), past the brief's 60 s budget per attempt on a three-model chain.
STREAM_SILENCE_S = 150
#: The execute and the trial reads are bounded as the script's POST is (curl ``--max-time 120``).
REQUEST_TIMEOUT_S = 120

#: The run's exit codes, read by the shell: a job was made; nothing was made; a job MAY exist.
CREATED, NOTHING_CREATED, MAY_EXIST = 0, 10, 18


# ---------------------------------------------------------------------------------------------
# The requests
# ---------------------------------------------------------------------------------------------

def understand_body(idea: str, notes: str = "") -> Dict[str, Any]:
    """The ``POST /v1/create/understand`` body for a person who typed ``idea`` and pasted ``notes``, if any."""
    return {"idea": idea, "detail": notes} if notes.strip() else {"idea": idea}


def execute_body(session_id: str, *, tier: str = "", language: str = "", no_music: bool = False) -> Dict[str, Any]:
    """The ``POST /v1/create/execute`` body an untouched Canvas sends for ``session_id``, in the frontend's key order.

    ``tier`` and ``language`` are the person's picks; empty means the control was left alone and sends nothing."""
    body: Dict[str, Any] = {"session_id": session_id, "content_spec": {"platforms": list(CANVAS_PLATFORMS)}}
    if language:
        body["language"] = language
    if tier:
        body["quality_tier"] = tier
        body["economy_mode"] = tier == "low"
    if no_music:
        body["music"] = False
    return body


def priced_body(*, tier: str, duration: float, visuals_on: bool = False) -> Dict[str, Any]:
    """The podcast request the api builds from the brief, in the keys the estimate and the ACK gate read: the tier the
    piece runs at and the longest length the run may make. The Canvas sends no visuals key, so the producer's own
    default decides what it may buy; ``visuals_on`` is the request for a brief whose pictures the api turns on itself."""
    body: Dict[str, Any] = {"quality_tier": tier or UNTOUCHED_TIER, "duration_min": float(duration)}
    return {**body, "wants_visuals": True} if visuals_on else body


def turns_visuals_on(event: Dict[str, Any]) -> bool:
    """Whether Create on this brief makes the piece with its pictures on although the run sends no visuals key: the api
    does it for an invented story on a paid account, and says so beside the brief (``execute_defaults``)."""
    return (event.get("execute_defaults") or {}).get("wants_visuals") is True


def _price_one_shape(w: Dict[str, Any], body: Dict[str, Any], *, short: bool,
                     images: vj.ImageQuote) -> vj.Estimate:
    grant = vj.producer_grant(w, body, short=short)
    clips = None
    if vj.counts_to_price(body, grant)[1] > 0:
        clips = vj.quote_purchased_clips(w, body, aspect="9:16" if short else "16:9")
    return vj.estimate(body, clips=clips, images=images, short=short, grant=grant)


def piece_estimate(workers_src: str, body: Dict[str, Any], *, visuals_body: Optional[Dict[str, Any]] = None,
                   notes_chars: int = 0) -> vj.Estimate:
    """The intake plus the piece: from the cheapest to the costliest shape the brief may choose, an episode or a short,
    each with what the producer may grant it, and each again as ``visuals_body`` when the run may make that too. Raises
    :class:`verification_job.PricingUnavailable` rather than guess."""
    if not workers_src:
        raise vj.PricingUnavailable("the piece may buy paid stills and a clip, and no --workers-src was given to "
                                    "price them")
    noise = io.StringIO()
    try:
        with contextlib.redirect_stdout(noise), contextlib.redirect_stderr(noise):
            w = vj._workers(workers_src)
            images = vj.quote_paid_images(w)
            shapes = [(name + note, _price_one_shape(w, one, short=short, images=images))
                      for one, note in ((body, ""), (visuals_body, " with its pictures on")) if one is not None
                      for name, short in (("an episode", False), ("a short", True))]
    except Exception as exc:
        tail = "\n".join(noise.getvalue().strip().splitlines()[-15:])
        if tail:
            print(f"(workers output before the failure)\n{tail}", file=sys.stderr)
        if isinstance(exc, vj.PricingUnavailable):
            raise
        raise vj.PricingUnavailable(f"the workers selector raised {type(exc).__name__}: {exc}") from exc
    each = "; ".join(f"as {name}: {e.text}" for name, e in shapes)
    detail = list(shapes[0][1].detail)
    intake_low, intake_high, intake_text = intake_band(notes_chars)
    lows = [e.low for _, e in shapes]
    highs = [e.high for _, e in shapes]
    if any(v is None for v in lows + highs):
        return vj.Estimate(text=f"unknown = {intake_text} + the piece, {each}", low=None, high=None,
                           detail=detail)
    lo = intake_low + min(float(v) for v in lows)   # type: ignore[arg-type]
    hi = intake_high + max(float(v) for v in highs)  # type: ignore[arg-type]
    return vj.Estimate(text=f"~{vj._span(lo, hi)} = {intake_text} + the piece, the costliest shape "
                            f"(the brief picks): {each}", low=lo, high=hi, detail=detail)


def plan(*, topic: str, duration: str, tier: str, language: str, workers_src: str,
         catalog_label: str = "", notes: str = "", no_music: bool = False, first_answer: str = "") -> Dict[str, Any]:
    """The requests of one intake run, its estimate and its ACK decision, as the shell reads them."""
    if not topic.strip():
        raise ValueError("--topic is the idea the person types, and it is empty")
    if len(notes) > NOTES_MAX_CHARS:
        raise ValueError(f"--notes-file holds {len(notes)} characters and the api reads {NOTES_MAX_CHARS}")
    longest = float(duration)
    if not longest > 0:
        raise ValueError(f"--duration {duration} is not a length a piece can have")
    if tier and tier not in PICKED_TIERS:
        raise ValueError(f"--tier {tier} is not one of {', '.join(PICKED_TIERS)}")
    payload = json.dumps({"understand": understand_body(topic, notes),
                          **({"first_answer": first_answer.strip()} if first_answer.strip() else {}),
                          "execute": execute_body(SESSION_PLACEHOLDER, tier=tier, language=language,
                                                  no_music=no_music)})
    body = priced_body(tier=tier, duration=longest)
    needs_ack, reason = vj.ack_decision(body)
    # A run the founder approves is priced with the pictures an invented story turns on. One that needs no approval is
    # not, and stops before Create on such a brief.
    est = piece_estimate(workers_src, body,
                         visuals_body=priced_body(tier=tier, duration=longest, visuals_on=True) if needs_ack else None,
                         notes_chars=len(notes.strip()))
    detail = list(est.detail)
    if detail and catalog_label:
        detail.insert(0, f"priced from {catalog_label}")
    steps = [
        ("then POST {api}" + ANSWER_PATH + "   (the first question, answered in the person's own words)"
         if first_answer.strip() else
         "then no answer: the person keeps every recommended option, so no POST {api}" + ANSWER_PATH + " is made"),
        "then POST {api}" + EXECUTE_PATH + f"   (the brief's session; the run stops before it when the brief is not "
        f"a short or an episode, or states no length or one over {longest:g} min"
        + ("" if needs_ack else ", or turns its pictures on, which this estimate leaves out") + ")",
    ]
    return {"payload": payload, "est": est.text, "est_low": est.low, "est_high": est.high, "est_detail": detail,
            "needs_ack": needs_ack, "ack_reason": reason, "warnings": [], "longest_minutes": longest,
            "visuals_priced": needs_ack,
            "tier_priced": body["quality_tier"], "understand_path": UNDERSTAND_PATH, "trial_path": TRIAL_PATH,
            "steps": steps}


# ---------------------------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------------------------

def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Clock:
    """Seconds since Begin (the moment the person sends their idea), on the monotonic clock."""

    def __init__(self, monotonic: Callable[[], float] = time.monotonic):
        self._monotonic = monotonic
        self._begin: Optional[float] = None

    def begin(self) -> None:
        self._begin = self._monotonic()

    def since_begin(self) -> Optional[float]:
        return None if self._begin is None else round(self._monotonic() - self._begin, 3)


def new_record(*, plan_doc: Dict[str, Any], owner: str, api_base: str) -> Dict[str, Any]:
    """The intake record before anything is sent. Every key is present from the start, so a run that stops early
    still leaves a record of the same shape, with what it reached filled in."""
    sent = json.loads(plan_doc["payload"])
    return {
        "record": "intake/1",
        "api_base": api_base,
        "owner": {"id": owner or "(the API key's own identity)", "trial": None},
        "asked": {"idea": sent["understand"]["idea"], "notes_chars": len(sent["understand"].get("detail") or ""),
                  "music_off": sent["execute"].get("music") is False, "longest_minutes": plan_doc["longest_minutes"],
                  "tier_sent": sent["execute"].get("quality_tier"), "tier_priced": plan_doc["tier_priced"],
                  "language_sent": sent["execute"].get("language")},
        "begin_at_utc": None,
        "begin_at_epoch_s": None,
        "understanding": {"progress": [], "brief_at_s": None, "material_at_s": None, "ended_at_s": None,
                          "error": None},
        "card": None,
        "questions": [],
        "answers_sent": {},
        "answer_call": "none: the person keeps every recommended option, and the Canvas folds nothing then",
        "brief_after_the_answer": None,
        "execute": {"body": None, "http": None, "reply": None, "took_s": None},
        "outcome": "not_started",
        "why": "",
        "job_id": None,
        "waits_s": {"to_first_progress": None, "to_brief": None, "to_material": None, "intake": None,
                    "execute": None, "begin_to_created": None, "begin_to_finished": None},
        "finished": None,
    }


def write_record(path: str, record: Dict[str, Any]) -> None:
    """Written whole and then moved into place, so a reader never sees half a record."""
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def kept_questions(brief: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each question as the person sees it, with the option they keep by not tapping: the recommended one."""
    out: List[Dict[str, Any]] = []
    for q in brief.get("questions") or []:
        if not isinstance(q, dict):
            continue
        options = [o for o in (q.get("options") or []) if isinstance(o, dict)]
        kept = next((o.get("label") for o in options if o.get("is_recommended")), None)
        out.append({"id": q.get("id"), "text": q.get("text"), "why": q.get("why"),
                    "options": [{"label": o.get("label"), "makes": o.get("makes"),
                                 "is_recommended": bool(o.get("is_recommended"))} for o in options],
                    "kept": kept})
    return out


def answer_body(session_id: str, questions: Sequence[Dict[str, Any]], words: str) -> Dict[str, Any]:
    """The ``POST /v1/create/understand/answer`` body for a person who answers the first question in their own words, or
    an empty one when the brief asked nothing."""
    if not questions:
        return {}
    return {"session_id": session_id, "answer_words": {str(questions[0]["id"]): words}}


def refusal_before_create(event: Dict[str, Any], longest: float, *, visuals_priced: bool) -> str:
    """Why the run will not press Create on this brief, or ``""`` when it will (see the module docstring)."""
    product = event.get("product")
    if product not in EXECUTED_PRODUCTS:
        return (f"the brief's product is {product!r}, and Create here makes only "
                f"{' or '.join(EXECUTED_PRODUCTS)} (the api answers 422 for the rest)")
    length = (event.get("brief") or {}).get("length_minutes")
    if not isinstance(length, (int, float)) or isinstance(length, bool) or length <= 0:
        return "the brief states no length, so the estimate cannot be said to cover the piece"
    if float(length) > longest + 1e-9:
        return (f"the brief asks for {float(length):g} min, longer than the {longest:g} min this run priced and was "
                f"approved for: say the length in the idea, or pass a larger --duration")
    if turns_visuals_on(event) and not visuals_priced:
        return ("the api makes this invented story with its pictures on, which this run did not price or ask approval "
                "for: run it at --tier medium, which does both")
    return ""


def _request(url: str, *, headers: Dict[str, str], body: Optional[Dict[str, Any]] = None,
             timeout: float) -> Any:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="GET" if body is None else "POST")
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310  (the api base is the script's own)


def _text_chunks(resp: Any) -> Iterator[str]:
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    while True:
        raw = resp.read1(4096) if hasattr(resp, "read1") else resp.read(4096)
        if not raw:
            tail = decoder.decode(b"", final=True)
            if tail:
                yield tail
            return
        yield decoder.decode(raw)


def _reply_json(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None


#: A stopped script sends the first; a closed terminal sends the second to the script and this run alike.
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


class ToldToStop(Exception):
    """The script that started the run was stopped before Create was sent."""


def run(*, api_base: str, plan_doc: Dict[str, Any], record_path: str, owner: str, owner_email: str, key: str,
        clock: Optional[Clock] = None, say: Callable[[str], None] = lambda m: print(m, file=sys.stderr)
        ) -> Tuple[int, Dict[str, Any]]:
    """The intake, then Create. Returns ``(exit code, record)``; the record is on disk on every path.

    A stop signal ends the run before Create. Once Create is sent it is let finish, so the job it bought is named."""
    clock = clock or Clock()
    record = new_record(plan_doc=plan_doc, owner=owner, api_base=api_base)
    sent = json.loads(plan_doc["payload"])
    longest = float(plan_doc["longest_minutes"])
    create_was_sent = False
    headers = {"Authorization": f"Bearer {key}"}
    if owner:
        headers["X-On-Behalf-Of"] = owner
        if owner_email:
            headers["X-On-Behalf-Of-Email"] = owner_email

    def stop(code: int, outcome: str, why: str) -> Tuple[int, Dict[str, Any]]:
        record["outcome"], record["why"] = outcome, why
        write_record(record_path, record)
        if why:
            say(why)
        return code, record

    # The record must be writable before anything is sent: an intake nobody can read back was spent for nothing.
    try:
        write_record(record_path, record)
    except OSError as exc:
        say(f"the intake record cannot be written at {record_path} ({exc}). Nothing was sent.")
        return NOTHING_CREATED, record

    def told_to_stop(_signum: int, _frame: Any) -> None:
        if not create_was_sent:
            for number in STOP_SIGNALS:   # a second one would interrupt the writing of the record
                signal.signal(number, signal.SIG_IGN)
            raise ToldToStop()

    before = {number: signal.signal(number, told_to_stop) for number in STOP_SIGNALS}
    try:
        # 1. The owner's trial, as the Canvas reads it on load. It changes nothing a run sends; it is recorded, and an
        #    exhausted trial stops the run before the intake spends anything.
        try:
            with _request(api_base + TRIAL_PATH, headers=headers, timeout=REQUEST_TIMEOUT_S) as resp:
                trial = _reply_json(resp.read())
            record["owner"]["trial"] = trial if isinstance(trial, dict) else {"unread": "the reply was not JSON"}
        except (urllib.error.URLError, OSError) as exc:
            record["owner"]["trial"] = {"unread": f"{type(exc).__name__}: {exc}"[:300]}
        trial = record["owner"]["trial"]
        if isinstance(trial, dict) and trial.get("exhausted") is True:
            return stop(NOTHING_CREATED, "trial_exhausted",
                        f"the owner's free trial is used up ({trial.get('used')} of {trial.get('cap')}): the Canvas "
                        "would not let this person create. Nothing was sent past the trial read, and nothing spent.")

        # 2. Begin: the idea goes to the understanding, and the person waits on its stream.
        clock.begin()
        record["begin_at_utc"], record["begin_at_epoch_s"] = _utc_now(), round(time.time(), 3)
        record["outcome"] = "understanding"
        write_record(record_path, record)
        und = record["understanding"]
        brief_event: Optional[Dict[str, Any]] = None
        stream_headers = {**headers, "Content-Type": "application/json", "Accept": "text/event-stream"}
        try:
            with _request(api_base + UNDERSTAND_PATH, headers=stream_headers, body=sent["understand"],
                          timeout=STREAM_SILENCE_S) as resp:
                for event in json_events(_text_chunks(resp)):
                    at = clock.since_begin()
                    kind = event.get("type")
                    if kind == "progress":
                        und["progress"].append({"step": event.get("step"), "done": event.get("done"),
                                                "total": event.get("total"), "at_s": at})
                    elif kind == "brief":
                        brief_event, und["brief_at_s"] = event, at
                        brief = event.get("brief") if isinstance(event.get("brief"), dict) else {}
                        record["card"] = {"session_id": event.get("session_id"), "product": event.get("product"),
                                          "title": event.get("title"), "brief": brief,
                                          "settings": event.get("intake_fields"), "material": None,
                                          "contested": None}
                        record["questions"] = kept_questions(brief)
                    elif kind == "material" and record["card"] is not None:
                        und["material_at_s"] = at
                        record["card"]["material"] = event.get("material")
                        record["card"]["contested"] = event.get("contested")
                    elif kind == "error":
                        und["error"] = {"code": event.get("code"), "message": event.get("message"), "at_s": at}
        except urllib.error.HTTPError as exc:
            und["error"] = {"http": exc.code, "message": exc.read().decode("utf-8", "replace")[:500],
                            "at_s": clock.since_begin()}
        except (urllib.error.URLError, OSError) as exc:
            und["error"] = {"transport": f"{type(exc).__name__}: {exc}"[:300], "at_s": clock.since_begin()}
        und["ended_at_s"] = clock.since_begin()
        waits = record["waits_s"]
        waits["to_first_progress"] = und["progress"][0]["at_s"] if und["progress"] else None
        waits["to_brief"], waits["to_material"] = und["brief_at_s"], und["material_at_s"]
        waits["intake"] = und["ended_at_s"]
        if brief_event is None:
            why = und["error"] or "the stream ended with no brief and no error"
            return stop(NOTHING_CREATED, "no_brief",
                        f"the intake wrote no brief ({json.dumps(why, ensure_ascii=False)[:300]}). No job was "
                        "created; the intake's own model calls were spent.")

        # 3. The person answers the first question, or keeps every recommendation (no fold call).
        session_id = str(brief_event.get("session_id") or "")
        words = sent.get("first_answer") or ""
        reply_to_send = answer_body(session_id, record["questions"], words) if words else {}
        if reply_to_send:
            try:
                with _request(api_base + ANSWER_PATH, headers={**headers, "Content-Type": "application/json"},
                              body=reply_to_send, timeout=STREAM_SILENCE_S) as resp:
                    folded = _reply_json(resp.read())
            except urllib.error.HTTPError as exc:
                folded = {"http": exc.code, "message": exc.read().decode("utf-8", "replace")[:300]}
            except (urllib.error.URLError, OSError) as exc:
                folded = {"transport": f"{type(exc).__name__}: {exc}"[:300]}
            record["answers_sent"] = reply_to_send["answer_words"]
            if not (isinstance(folded, dict) and isinstance(folded.get("brief"), dict)):
                record["answer_call"] = "failed"
                return stop(NOTHING_CREATED, "answer_refused",
                            f"the api did not take the answer ({json.dumps(folded, ensure_ascii=False)[:300]}). No job "
                            "was created; the intake's own model calls were spent.")
            record["answer_call"] = f"answered in {round((clock.since_begin() or 0.0) - und['ended_at_s'], 1)} s"
            record["brief_after_the_answer"] = folded["brief"]
            brief_event = {**brief_event, **{k: folded[k] for k in ("product", "brief", "intake_fields") if folded.get(k)}}
        elif words:
            record["answer_call"] = "none: the brief asked no question"

        # 4. Create, unless the run must not.
        refusal = refusal_before_create(brief_event, longest, visuals_priced=plan_doc["visuals_priced"])
        if refusal:
            return stop(NOTHING_CREATED, "refused_before_create",
                        f"Create was not pressed: {refusal}. No job was created; the intake's own model calls were "
                        "spent.")
        if not session_id:
            return stop(NOTHING_CREATED, "refused_before_create",
                        "Create was not pressed: the brief named no session. No job was created; the intake's own "
                        "model calls were spent.")
        body = {**sent["execute"], "session_id": session_id}
        record["execute"]["body"] = body
        t0 = clock.since_begin() or 0.0
        # On disk before it is sent: a runner killed while Create is in flight leaves a record that says so.
        record["outcome"] = "execute_sent"
        write_record(record_path, record)
        create_was_sent = True
        try:
            with _request(api_base + EXECUTE_PATH, headers={**headers, "Content-Type": "application/json"},
                          body=body, timeout=REQUEST_TIMEOUT_S) as resp:
                code, reply = resp.status, _reply_json(resp.read())
        except urllib.error.HTTPError as exc:
            code, reply = exc.code, _reply_json(exc.read())
        except (urllib.error.URLError, OSError) as exc:
            record["execute"]["took_s"] = round((clock.since_begin() or 0.0) - t0, 3)
            return stop(MAY_EXIST, "unknown",
                        f"Create failed at the transport level ({type(exc).__name__}: {exc}). A job MAY have been "
                        "created and charged: check the owner's library before re-running.")
        record["execute"].update({"http": code, "reply": reply,
                                  "took_s": round((clock.since_begin() or 0.0) - t0, 3)})
        waits["execute"] = record["execute"]["took_s"]
        job_id = created_job_id(reply)
        if 200 <= code < 300 and job_id:
            record["job_id"] = job_id
            waits["begin_to_created"] = clock.since_begin()
            return stop(CREATED, "created", "")
        if 400 <= code < 500 or (200 <= code < 300 and isinstance(reply, dict)
                                 and reply.get("content_type") == "refused"):
            # Execute's 4xx are raised before a job is written or charged (auth, the creation gate, validation, the
            # trial and quota checks), and its content refusal answers 200 with no content before execute_plan runs.
            return stop(NOTHING_CREATED, "rejected",
                        f"the api REFUSED Create (HTTP {code}); no job was created. Reply: "
                        f"{json.dumps(reply, ensure_ascii=False)[:500]}")
        return stop(MAY_EXIST, "unknown",
                    f"Create answered HTTP {code} with no job id. A job MAY have been created and charged: check the "
                    f"owner's library before re-running. Reply: {json.dumps(reply, ensure_ascii=False)[:500]}")
    except ToldToStop:
        spent = "the intake's own model calls may have been spent" if record["begin_at_utc"] else "nothing was spent"
        return stop(NOTHING_CREATED, "told_to_stop", f"The run was told to stop before Create. No job was created; {spent}.")
    except Exception as exc:  # noqa: BLE001 — a crash after Create was sent leaves a job that MAY exist
        code = MAY_EXIST if create_was_sent else NOTHING_CREATED
        return stop(code, "crashed", f"the intake run stopped on {type(exc).__name__}: {exc}"
                    + (": a job MAY exist" if code == MAY_EXIST else ": Create was never sent"))
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def record_finish(record_path: str, *, exit_code: int, last_status: str, video_expected: bool,
                  now_epoch_s: Optional[float] = None) -> Dict[str, Any]:
    """How the wait for the finished piece ended, and the seconds from Begin to then (the poll's resolution: 15 s for
    the audio, 60 s for a video)."""
    with open(record_path, encoding="utf-8") as fh:
        record = json.load(fh)
    now = time.time() if now_epoch_s is None else now_epoch_s
    begin = record.get("begin_at_epoch_s")
    since = round(now - float(begin), 1) if isinstance(begin, (int, float)) else None
    record["finished"] = {"exit_code": exit_code, "gradeable": exit_code == 0, "last_status": last_status or None,
                          "waited_for": "video" if video_expected else "audio", "at_utc": _utc_now()}
    record["waits_s"]["begin_to_finished"] = since if exit_code == 0 else None
    record["finished"]["begin_to_stop_s"] = since
    write_record(record_path, record)
    return record


# ---------------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="the requests, the estimate and the ACK decision, as one JSON object")
    p.add_argument("--topic", required=True)
    p.add_argument("--duration", required=True, help="the longest piece the run may make, in minutes")
    p.add_argument("--tier", default="", help="the quality the person picked; empty: untouched (medium)")
    p.add_argument("--language", default="", help="the language the person picked; empty: untouched")
    p.add_argument("--notes-file", default="", help="the text the person pasted beside the idea")
    p.add_argument("--no-music", action="store_true", help="the person turned music off")
    p.add_argument("--first-answer", default="", help="the person's own words for the first question; empty: none answered")
    p.add_argument("--workers-src", default="")
    p.add_argument("--catalog-label", default="")

    r = sub.add_parser("run", help="the intake, then Create; the key is read from TEST_API_KEY, never argv")
    r.add_argument("--api-base", required=True)
    r.add_argument("--plan", required=True, help="the JSON `plan` printed")
    r.add_argument("--record", required=True, help="where the intake record is written")
    r.add_argument("--on-behalf-of", default="")
    r.add_argument("--on-behalf-of-email", default="")

    f = sub.add_parser("record-finish", help="add how the wait for the finished piece ended")
    f.add_argument("--record", required=True)
    f.add_argument("--exit-code", type=int, required=True)
    f.add_argument("--last-status", default="")
    f.add_argument("--video-expected", default="no", choices=("yes", "no"),
                   help="the wait read the piece as a video (the wait's own VIDEO_EXPECTED)")

    args = ap.parse_args(argv)
    if args.cmd == "plan":
        try:
            out = plan(topic=args.topic, duration=args.duration, tier=args.tier, language=args.language,
                       workers_src=args.workers_src, catalog_label=args.catalog_label, no_music=args.no_music,
                       first_answer=args.first_answer,
                       notes=Path(args.notes_file).read_text(encoding="utf-8") if args.notes_file else "")
        except (vj.PricingUnavailable, ValueError, OSError) as exc:
            print(f"cannot plan this intake run: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(out))
        return 0
    if args.cmd == "run":
        key = os.environ.get("TEST_API_KEY", "")
        if not key:
            print("TEST_API_KEY is not in the environment. Nothing was sent.", file=sys.stderr)
            return NOTHING_CREATED
        code, record = run(api_base=args.api_base, plan_doc=json.loads(args.plan), record_path=args.record,
                           owner=args.on_behalf_of, owner_email=args.on_behalf_of_email, key=key)
        card = record.get("card") or {}
        print(json.dumps({"outcome": record["outcome"], "job_id": record.get("job_id") or "",
                          "product": card.get("product") or ""}))
        return code
    record_finish(args.record, exit_code=args.exit_code, last_status=args.last_status,
                  video_expected=args.video_expected == "yes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
