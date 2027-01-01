"""create_verification_job.sh --through-intake and scripts/verification_intake.py, with NOTHING sent to the api.

Every run here is ``--dry-run``, a run the script refuses before it sends anything, or a run against ``FakeApi``: a
local HTTP server on 127.0.0.1 that plays the three doors the intake calls (the trial read, the understanding stream,
Create) and records every request. The shell runs in the harness of ``test_create_verification_job.py``: a scratch copy
whose one changed line is ``ACK_FILE``, dead endpoints, a dummy key, ``curl`` and ``gcloud`` stubbed. Every idea, id and
address here is synthetic: this repository is public.

The contract pins read the doors from the code that serves them, at ``origin/main`` of the kitesforu-api and
kitesforu-frontend checkouts; each SKIPS, and says so, only when that checkout is absent.

Offline and $0.
"""
from __future__ import annotations

import ast
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

QA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QA / "scripts"))
import verification_intake as vi  # noqa: E402
from kitesforu_qa.event_stream import json_events  # noqa: E402
from test_create_verification_job import DEAD, Harness, snap  # noqa: E402

API_REPO = Path(os.environ.get("KFU_API_REPO") or "/Users/vikrantbhosale/gitprojects/kitesforu/kitesforu-api")
FRONTEND_REPO = Path(os.environ.get("KFU_FRONTEND_REPO")
                     or "/Users/vikrantbhosale/gitprojects/kitesforu/kitesforu-frontend")

IDEA = "A 30-second explainer: why does bread go stale?"
#: A synthetic free owner and a synthetic address: the shapes the api takes, naming nobody.
FREE_OWNER = ("--on-behalf-of", "test_synthetic_free", "--on-behalf-of-email", "owner@example.com")
INTAKE = ("--through-intake", "--topic", IDEA)


@pytest.fixture
def harness(tmp_path):
    return Harness(tmp_path)


# ---------------------------------------------------------------------------------------------
# A local stand-in for the api's three doors
# ---------------------------------------------------------------------------------------------

FREE_TRIAL = {"tier": "free", "is_free_tier": True, "used": 0, "cap": 10, "remaining": 10, "exhausted": False}


def brief_event(*, product: Optional[str] = "short", length: Any = 0.5, visuals_on: bool = False) -> Dict[str, Any]:
    """A ``brief`` event in the shape the api streams (``intake_stream.py``), synthetic throughout."""
    return {"type": "brief", "session_id": "ses_synthetic_1", "product": product, "title": "Why bread goes stale",
            "brief": {"idea": {"text": "Staling is water moving, not drying out.", "source": "derived:understanding",
                               "quote": ""},
                      "piece": {"text": "A 30-second vertical short.", "source": "stated:user_words",
                                "quote": "30-second"},
                      "length_minutes": length, "truth_kind": "invented" if visuals_on else "real", "aspect_ratio": "9:16",
                      "questions": [{"id": "q_audience", "text": "Who will watch it?", "why": "It sets the words.",
                                     "options": [{"label": "Curious adults", "makes": "plain words",
                                                  "is_recommended": True},
                                                 {"label": "Children", "makes": "simpler words",
                                                  "is_recommended": False}],
                                     "answer": "", "answer_words": ""}],
                      "questions_not_asked": [{"text": "Which bread?", "why_not": "Any loaf shows it."}],
                      "material": []},
            "execute_defaults": {"wants_visuals": True} if visuals_on else {},
            "intake_fields": [{"key": "quality_tier", "kind": "quality_picker", "value": "medium"}]}


def standard_events() -> List[Dict[str, Any]]:
    return [{"type": "progress", "step": "purpose", "done": 1, "total": 8},
            {"type": "progress", "step": "audience", "done": 2, "total": 8},
            brief_event(),
            {"type": "material", "session_id": "ses_synthetic_1",
             "material": [{"text": "Starch recrystallises as it cools.", "basis": "scholarship", "kind": "scholarship",
                           "confidence": "high", "source": "", "is_struck": False}],
             "contested": []}]


class FakeApi:
    """The trial read, the understanding stream and Create, on 127.0.0.1. ``requests`` holds every request it got:
    ``(method, path, headers, json body)``. ``execute`` is ``(http, body)`` or ``"drop"`` (close with no reply)."""

    def __init__(self, *, trial: Optional[Dict[str, Any]] = None, events: Optional[List[Dict[str, Any]]] = None,
                 understand_http: int = 200, execute: Any = (200, None), understand_takes_s: float = 0.0,
                 execute_takes_s: float = 0.0, answer: Any = (502, {"detail": "not expected"})):
        self.answer = answer
        self.trial = FREE_TRIAL if trial is None else trial
        self.events = standard_events() if events is None else events
        self.understand_http = understand_http
        self.understand_takes_s = understand_takes_s
        self.execute_takes_s = execute_takes_s
        self.execute = execute if execute != (200, None) else (
            200, {"content_id": "job_test_1", "content_type": "podcast", "redirect_url": "/watch/job_test_1"})
        self.requests: List[Tuple[str, str, Dict[str, str], Any]] = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"   # the reply ends when the connection closes, as a stream does

            def log_message(self, *_a):
                return

            def _record(self) -> Any:
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                body = json.loads(raw) if raw else None
                api.requests.append((self.command, self.path, dict(self.headers), body))
                return body

            def _json(self, code: int, body: Any) -> None:
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                self._record()
                if self.path == vi.TRIAL_PATH:
                    self._json(200, api.trial)
                else:
                    self._json(404, {"detail": "not here"})

            def do_POST(self):  # noqa: N802
                self._record()
                if self.path == vi.UNDERSTAND_PATH:
                    time.sleep(api.understand_takes_s)
                    if api.understand_http != 200:
                        self._json(api.understand_http, {"detail": "refused"})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    text = "".join(f"data: {json.dumps(e)}\n\n" for e in api.events)
                    # In three uneven pieces, so a frame arrives split across reads, as a real stream's do.
                    for piece in (text[:7], text[7:len(text) // 2], text[len(text) // 2:]):
                        self.wfile.write(piece.encode())
                        self.wfile.flush()
                elif self.path == vi.ANSWER_PATH:
                    self._json(*api.answer)
                elif self.path == vi.EXECUTE_PATH:
                    time.sleep(api.execute_takes_s)
                    if api.execute == "drop":
                        self.close_connection = True
                        return
                    self._json(*api.execute)
                else:
                    self._json(404, {"detail": "not here"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "FakeApi":
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._server.shutdown()
        self._server.server_close()

    def paths(self) -> List[str]:
        return [f"{m} {p}" for m, p, _h, _b in self.requests]


def plan_doc(*, longest: float = 0.5, tier: str = "", language: str = "") -> Dict[str, Any]:
    """What ``plan`` hands ``run``, without the pricing (which ``run`` never reads)."""
    return {"payload": json.dumps({"understand": vi.understand_body(IDEA),
                                   "execute": vi.execute_body(vi.SESSION_PLACEHOLDER, tier=tier, language=language)}),
            "longest_minutes": longest, "visuals_priced": False, "tier_priced": tier or vi.UNTOUCHED_TIER}


def run_against(api: FakeApi, record: Path, **kw: Any) -> Tuple[int, Dict[str, Any]]:
    said: List[str] = []
    code, rec = vi.run(api_base=api.url, plan_doc=kw.pop("plan", plan_doc()), record_path=str(record),
                       owner="test_synthetic_free", owner_email="owner@example.com", key="dummy-test-key",
                       say=said.append, **kw)
    rec["_said"] = said
    return code, rec


NO_PROXY_ENV = {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}


@pytest.fixture(autouse=True)
def _local_server_bypasses_proxies(monkeypatch):
    """The fake api is local; a proxy from the developer's environment must not stand between them."""
    for k, v in NO_PROXY_ENV.items():
        monkeypatch.setenv(k, v)


# ---------------------------------------------------------------------------------------------
# The run, against the local api
# ---------------------------------------------------------------------------------------------

#: The record's shape, pinned: the critics read these keys.
RECORD_KEYS = {"record", "api_base", "owner", "asked", "begin_at_utc", "begin_at_epoch_s", "understanding", "card",
               "questions", "answers_sent", "answer_call", "brief_after_the_answer", "execute", "outcome", "why", "job_id", "waits_s", "finished"}
WAIT_KEYS = {"to_first_progress", "to_brief", "to_material", "intake", "execute", "begin_to_created",
             "begin_to_finished"}
CARD_KEYS = {"session_id", "product", "title", "brief", "settings", "material", "contested"}
QUESTION_KEYS = {"id", "text", "why", "options", "kept"}


def test_the_run_records_the_questions_the_card_the_answers_and_every_wait(tmp_path):
    record = tmp_path / "r.json"
    with FakeApi() as api:
        code, rec = run_against(api, record)
    assert code == vi.CREATED, rec["_said"]
    on_disk = json.loads(record.read_text())
    assert set(on_disk) == RECORD_KEYS
    assert set(on_disk["waits_s"]) == WAIT_KEYS and set(on_disk["card"]) == CARD_KEYS
    assert on_disk["outcome"] == "created" and on_disk["job_id"] == "job_test_1"
    assert on_disk["owner"] == {"id": "test_synthetic_free", "trial": FREE_TRIAL}
    assert on_disk["asked"]["notes_chars"] == 0 and on_disk["asked"]["music_off"] is False
    # The questions, as asked, with the option the person keeps by not tapping.
    (q,) = on_disk["questions"]
    assert set(q) == QUESTION_KEYS and q["text"] == "Who will watch it?" and q["kept"] == "Curious adults"
    assert [o["label"] for o in q["options"]] == ["Curious adults", "Children"]
    # The card the person reads: the brief whole, its settings and the material that came after it.
    assert on_disk["card"]["brief"]["piece"]["quote"] == "30-second"
    assert on_disk["card"]["brief"]["questions_not_asked"][0]["text"] == "Which bread?"
    assert on_disk["card"]["material"][0]["text"].startswith("Starch")
    assert on_disk["card"]["settings"][0]["key"] == "quality_tier"
    # The answers sent: none, and the fold was never called.
    assert on_disk["answers_sent"] == {} and "keeps every recommended option" in on_disk["answer_call"]
    assert api.paths() == [f"GET {vi.TRIAL_PATH}", f"POST {vi.UNDERSTAND_PATH}", f"POST {vi.EXECUTE_PATH}"]
    # Create carries the brief's session and nothing the person left alone.
    assert api.requests[2][3] == {"session_id": "ses_synthetic_1", "content_spec": {"platforms": ["youtube"]}}
    assert on_disk["execute"]["body"] == api.requests[2][3] and on_disk["execute"]["http"] == 200
    # Every wait is a number of seconds from Begin, in the order the person meets them.
    w = on_disk["waits_s"]
    assert [p["step"] for p in on_disk["understanding"]["progress"]] == ["purpose", "audience"]
    assert 0 <= w["to_first_progress"] <= w["to_brief"] <= w["to_material"] <= w["intake"] <= w["begin_to_created"]
    assert w["execute"] is not None and w["begin_to_finished"] is None and on_disk["finished"] is None
    assert isinstance(on_disk["begin_at_epoch_s"], float)


def _answering_plan() -> Dict[str, Any]:
    doc = plan_doc()
    return {**doc, "payload": json.dumps({**json.loads(doc["payload"]), "first_answer": "My neighbour, who bakes."})}


def test_the_first_question_is_answered_before_create(tmp_path):
    folded = {"session_id": "ses_synthetic_1", "product": "short", "brief": {**brief_event()["brief"], "title": "For a baker"}}
    with FakeApi(answer=(200, folded)) as api:
        code, rec = run_against(api, tmp_path / "r.json", plan=_answering_plan())
    assert code == vi.CREATED, rec["_said"]
    assert api.paths()[1:] == [f"POST {vi.UNDERSTAND_PATH}", f"POST {vi.ANSWER_PATH}", f"POST {vi.EXECUTE_PATH}"]
    asked = rec["questions"][0]["id"]
    assert api.requests[2][3] == {"session_id": "ses_synthetic_1", "answer_words": {asked: "My neighbour, who bakes."}}
    assert rec["answers_sent"] == {asked: "My neighbour, who bakes."}
    assert rec["brief_after_the_answer"]["title"] == "For a baker"


@pytest.mark.parametrize("answer, outcome", [
    ((502, {"detail": "not folded"}), "answer_refused"),
    ((200, {"product": "short", "brief": {**brief_event()["brief"], "length_minutes": 3}}), "refused_before_create"),
])
def test_create_is_not_pressed_when_the_answer_fails_or_makes_the_piece_longer(tmp_path, answer, outcome):
    with FakeApi(answer=answer) as api:
        code, rec = run_against(api, tmp_path / "r.json", plan=_answering_plan())
    assert code == vi.NOTHING_CREATED and rec["outcome"] == outcome
    assert f"POST {vi.EXECUTE_PATH}" not in api.paths()


def test_the_run_sends_the_owner_and_the_key_on_every_request(tmp_path):
    with FakeApi() as api:
        run_against(api, tmp_path / "r.json")
    for _method, path, headers, _b in api.requests:
        assert headers.get("Authorization") == "Bearer dummy-test-key", path
        assert headers.get("X-On-Behalf-Of") == "test_synthetic_free", path
        assert headers.get("X-On-Behalf-Of-Email") == "owner@example.com", path
    assert api.requests[1][2].get("Accept") == "text/event-stream"


@pytest.mark.parametrize("brief, needle", [
    (brief_event(length=1.5), "asks for 1.5 min, longer than the 0.5 min"),
    (brief_event(length=None), "states no length"),
    (brief_event(product="course"), "product is 'course'"),
    (brief_event(product=None), "product is None"),
    (brief_event(visuals_on=True), "with its pictures on"),
])
def test_create_is_not_pressed_on_a_brief_the_estimate_does_not_describe(tmp_path, brief, needle):
    events = [e if e.get("type") != "brief" else brief for e in standard_events()]
    record = tmp_path / "r.json"
    with FakeApi(events=events) as api:
        code, rec = run_against(api, record)
    assert code == vi.NOTHING_CREATED
    assert f"POST {vi.EXECUTE_PATH}" not in api.paths(), "Create was pressed on a brief the run was not priced for"
    on_disk = json.loads(record.read_text())
    assert on_disk["outcome"] == "refused_before_create" and needle in on_disk["why"]
    assert on_disk["questions"], "a refused brief's questions must still be in the record for the critics"


def test_the_record_says_what_was_pasted_and_that_the_music_was_off(tmp_path):
    doc = plan_doc()
    sent = json.loads(doc["payload"])
    sent["understand"]["detail"], sent["execute"]["music"] = "x" * 1234, False
    with FakeApi() as api:
        _code, rec = run_against(api, tmp_path / "r.json", plan={**doc, "payload": json.dumps(sent)})
    assert (rec["asked"]["notes_chars"], rec["asked"]["music_off"]) == (1234, True)


def test_a_run_priced_with_the_pictures_presses_create_on_an_invented_story(tmp_path):
    events = [brief_event(visuals_on=True) if e.get("type") == "brief" else e for e in standard_events()]
    with FakeApi(events=events) as api:
        code, rec = run_against(api, tmp_path / "r.json", plan={**plan_doc(), "visuals_priced": True})
    assert (code, rec["outcome"]) == (vi.CREATED, "created"), rec["_said"]


@pytest.mark.parametrize("execute", [(200, None), (500, {"detail": "error"})])
def test_a_record_that_cannot_be_written_after_create_still_says_a_job_may_exist(tmp_path, monkeypatch, execute):
    write, failed = vi.write_record, []

    def fails_once_after_create(path, record):
        if record["execute"]["http"] is not None and not failed:
            failed.append(True)
            raise OSError("no space left on device")
        write(path, record)

    monkeypatch.setattr(vi, "write_record", fails_once_after_create)
    with FakeApi(execute=execute) as api:
        code, rec = run_against(api, tmp_path / "r.json")
    assert failed and (code, rec["outcome"]) == (vi.MAY_EXIST, "crashed")
    assert "a job MAY exist" in rec["why"]


def test_the_record_on_disk_says_create_was_sent_while_it_is_in_flight(tmp_path, monkeypatch):
    record, seen, request = tmp_path / "r.json", [], vi._request

    def looks_at_the_disk(url, **kw):
        if url.endswith(vi.EXECUTE_PATH):
            seen.append(json.loads(record.read_text()))
        return request(url, **kw)

    monkeypatch.setattr(vi, "_request", looks_at_the_disk)
    with FakeApi() as api:
        run_against(api, record)
    (at_create,) = seen
    assert at_create["outcome"] == "execute_sent" and at_create["execute"]["body"] and at_create["questions"]


@pytest.mark.parametrize("mark", ["\u2028", "\u2029", "\u0085"])
def test_a_brief_that_quotes_an_odd_line_break_is_read(mark):
    event = {"type": "brief", "title": f"one{mark}two"}
    assert list(json_events([f"data: {json.dumps(event, ensure_ascii=False)}\n\n"])) == [event]


def test_an_exhausted_trial_stops_the_run_before_the_intake_spends(tmp_path):
    with FakeApi(trial={**FREE_TRIAL, "used": 10, "remaining": 0, "exhausted": True}) as api:
        code, rec = run_against(api, tmp_path / "r.json")
    assert code == vi.NOTHING_CREATED and rec["outcome"] == "trial_exhausted"
    assert api.paths() == [f"GET {vi.TRIAL_PATH}"]


@pytest.mark.parametrize("events, http", [
    ([{"type": "progress", "step": "purpose", "done": 1, "total": 8},
      {"type": "error", "code": "moderation_flagged", "message": "refused"}], 200),
    ([], 200),
    (None, 403),
])
def test_an_intake_with_no_brief_creates_nothing(tmp_path, events, http):
    with FakeApi(events=events, understand_http=http) as api:
        code, rec = run_against(api, tmp_path / "r.json")
    assert code == vi.NOTHING_CREATED and rec["outcome"] == "no_brief"
    assert f"POST {vi.EXECUTE_PATH}" not in api.paths()


@pytest.mark.parametrize("execute, code, outcome", [
    ((429, {"detail": "Free tier limited to 30-second previews."}), vi.NOTHING_CREATED, "rejected"),
    ((402, {"detail": {"error_code": "trial_exhausted"}}), vi.NOTHING_CREATED, "rejected"),
    ((200, {"content_id": "", "content_type": "refused", "redirect_url": "", "refusal_message": "no"}),
     vi.NOTHING_CREATED, "rejected"),
    ((500, {"detail": "error"}), vi.MAY_EXIST, "unknown"),
    ((200, {"content_type": "podcast"}), vi.MAY_EXIST, "unknown"),
    ("drop", vi.MAY_EXIST, "unknown"),
])
def test_create_is_classified_by_what_it_says_about_the_job(tmp_path, execute, code, outcome):
    with FakeApi(execute=execute) as api:
        got, rec = run_against(api, tmp_path / "r.json")
    assert (got, rec["outcome"]) == (code, outcome), rec["_said"]
    assert rec["job_id"] is None


def test_an_unwritable_record_stops_the_run_before_anything_is_sent(tmp_path):
    with FakeApi() as api:
        code, rec = run_against(api, tmp_path / "no-such-dir" / "r.json")
    assert code == vi.NOTHING_CREATED and api.requests == []
    assert "cannot be written" in rec["_said"][0]


def test_the_finished_wait_is_written_into_the_record(tmp_path):
    record = tmp_path / "r.json"
    with FakeApi() as api:
        run_against(api, record)
    begin = json.loads(record.read_text())["begin_at_epoch_s"]
    rec = vi.record_finish(str(record), exit_code=0, last_status="completed", video_expected=True,
                           now_epoch_s=begin + 412.0)
    assert rec["finished"]["gradeable"] is True and rec["finished"]["waited_for"] == "video"
    assert rec["waits_s"]["begin_to_finished"] == 412.0
    rec = vi.record_finish(str(record), exit_code=4, last_status="running", video_expected=False,
                           now_epoch_s=begin + 1800.0)
    assert rec["waits_s"]["begin_to_finished"] is None, "a wait that ran out is not a finished piece"
    assert rec["finished"]["begin_to_stop_s"] == 1800.0 and rec["finished"]["exit_code"] == 4


# ---------------------------------------------------------------------------------------------
# The plan: requests, estimate and ACK, $0
# ---------------------------------------------------------------------------------------------

def test_an_untouched_create_sends_no_tier_and_a_picked_one_is_sent():
    assert vi.execute_body("s") == {"session_id": "s", "content_spec": {"platforms": ["youtube"]}}
    assert vi.execute_body("s", tier="low", language="hi-IN") == {
        "session_id": "s", "content_spec": {"platforms": ["youtube"]}, "language": "hi-IN", "quality_tier": "low",
        "economy_mode": True}
    assert vi.priced_body(tier="", duration=0.5) == {"quality_tier": "medium", "duration_min": 0.5}


def test_the_plan_prices_the_costlier_shape_and_gates_the_default_at_medium(workers_src):
    out = vi.plan(topic=IDEA, duration="0.5", tier="", language="", workers_src=workers_src)
    assert out["needs_ack"] is True and out["ack_reason"] == "tier=medium "
    assert out["est"].startswith("~$") and "intake ~$0.034-0.059" in out["est"]
    assert "as an episode" in out["est"] and "as a short" in out["est"]
    assert out["est_low"] < out["est_high"]
    pasted = vi.plan(topic=IDEA, duration="0.5", tier="", language="", workers_src=workers_src, notes="x" * 50_000)
    assert pasted["est_low"] - out["est_low"] == pytest.approx(0.08, abs=0.005)
    low = vi.plan(topic=IDEA, duration="0.5", tier="low", language="", workers_src=workers_src)
    assert low["needs_ack"] is False and low["est_high"] < out["est_high"]
    # An approved run covers an invented story's pictures; one that needs no approval leaves them out, and stops on them.
    assert "with its pictures on" in out["est"] and out["visuals_priced"] is True
    assert "with its pictures on" not in low["est"] and low["visuals_priced"] is False


def test_the_estimate_runs_from_the_cheapest_shape_to_the_costliest(monkeypatch):
    prices = {(False, False): (1.0, 2.0), (False, True): (0.5, 3.0), (True, False): (4.0, 9.0), (True, True): (5.0, 6.0)}
    monkeypatch.setattr(vi.vj, "_workers", lambda _src: {})
    monkeypatch.setattr(vi.vj, "quote_paid_images", lambda _w: None)
    monkeypatch.setattr(vi, "_price_one_shape", lambda _w, body, *, short, images: vi.vj.Estimate(
        text="x", low=prices["wants_visuals" in body, short][0], high=prices["wants_visuals" in body, short][1], detail=[]))
    plain, pictures = vi.priced_body(tier="", duration=0.5), vi.priced_body(tier="", duration=0.5, visuals_on=True)
    both = vi.piece_estimate("src", plain, visuals_body=pictures)
    assert (both.low, both.high) == pytest.approx((0.534, 9.059))
    assert vi.piece_estimate("src", plain).high == pytest.approx(3.059)
    notes = vi.piece_estimate("src", plain, notes_chars=50_000)
    assert (notes.low, notes.high) == pytest.approx((0.614, 3.139)) and "50000 characters of notes" in notes.text


@pytest.mark.parametrize("wrong", [{"tier": "banana"}, {"duration": "0"}])
def test_a_tier_or_a_length_no_piece_has_is_refused_before_the_intake(wrong):
    with pytest.raises(ValueError):
        vi.plan(**{"topic": IDEA, "duration": "0.5", "tier": "", "language": "", "workers_src": "unused", **wrong})


def test_a_piece_the_plan_cannot_price_is_refused():
    with pytest.raises(vi.vj.PricingUnavailable, match="no --workers-src"):
        vi.plan(topic=IDEA, duration="0.5", tier="", language="", workers_src="")


# ---------------------------------------------------------------------------------------------
# The shell: --through-intake
# ---------------------------------------------------------------------------------------------

def test_the_intake_dry_run_prints_every_request_and_the_estimate_and_sends_nothing(harness, workers_src):
    r = harness.run(*INTAKE, *FREE_OWNER, "--dry-run", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"understand": {"idea": IDEA},
                                    "execute": {"session_id": vi.SESSION_PLACEHOLDER,
                                                "content_spec": {"platforms": ["youtube"]}}}
    err = r.stderr
    order = [f"GET {DEAD}{vi.TRIAL_PATH}", f"POST {DEAD}{vi.UNDERSTAND_PATH}",
             "-H 'Authorization: Bearer <TEST_API_KEY redacted>'", "-H 'X-On-Behalf-Of: test_synthetic_free'",
             "-H 'X-On-Behalf-Of-Email: owner@example.com'", "-H 'Accept: text/event-stream'",
             f"no POST {DEAD}{vi.ANSWER_PATH}", f"then POST {DEAD}{vi.EXECUTE_PATH}"]
    at = [err.find(s) for s in order]
    assert -1 not in at and at == sorted(at), dict(zip(order, at, strict=True))
    assert "over 0.5 min" in err and "quality_tier=medium (untouched)" in err
    assert "a real run would need the ACK (tier=medium ) est=~$" in err
    assert harness.calls() == [], "an intake dry run called a network binary"


def test_a_picked_tier_and_language_reach_create_and_a_low_short_piece_needs_no_ack(harness, workers_src):
    r = harness.run(*INTAKE, "--tier", "low", "--language", "hi-IN", "--dry-run", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["execute"] == {"session_id": vi.SESSION_PLACEHOLDER,
                                               "content_spec": {"platforms": ["youtube"]}, "language": "hi-IN",
                                               "quality_tier": "low", "economy_mode": True}
    assert "would need the ACK" not in r.stderr and "quality_tier=low (picked)" in r.stderr


def test_the_notes_and_the_music_switch_reach_the_requests(harness, workers_src, tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("The harbour bell rang 41 times.", encoding="utf-8")
    env = {"WORKERS_SRC": workers_src}
    r = harness.run(*INTAKE, "--notes-file", str(notes), "--no-music", "--first-answer", "A baker", "--dry-run", env=env)
    assert r.returncode == 0, r.stderr
    sent = json.loads(r.stdout)
    assert sent["first_answer"] == "A baker"
    assert sent["understand"]["detail"] == "The harbour bell rang 41 times." and sent["execute"]["music"] is False
    untouched = json.loads(harness.run(*INTAKE, "--dry-run", env=env).stdout)
    assert "detail" not in untouched["understand"] and "music" not in untouched["execute"]


@pytest.mark.parametrize("flag", [("--notes-file", "x.txt"), ("--no-music",), ("--first-answer", "me")])
def test_the_notes_and_the_music_switch_are_refused_without_the_intake(harness, flag):
    r = harness.run(*flag, "--dry-run")
    assert r.returncode == 1 and "add --through-intake" in r.stderr, r.stderr


def test_notes_the_api_would_refuse_are_refused_before_anything_is_sent(harness, workers_src, tmp_path):
    notes = tmp_path / "long.txt"
    notes.write_text("a" * (vi.NOTES_MAX_CHARS + 1), encoding="utf-8")
    r = harness.run(*INTAKE, "--notes-file", str(notes), "--dry-run", env={"WORKERS_SRC": workers_src})
    assert r.returncode == 1 and "the api reads 50000" in r.stderr, r.stderr


#: Each refusal the plain path makes, beside the same refusal on the intake path: (plain args, intake args, exit).
SAME_REFUSALS = [
    (("--tier", "medium"), (), 3),                                              # the founder ACK
    (("--on-behalf-of", "someone@example.com"), ("--on-behalf-of", "someone@example.com"), 2),
    (("--duration", "ten"), ("--duration", "ten"), 1),
    (("--topic",), ("--intake-record",), 1),                                    # a flag with no value
    (("--course", "--writeup"), ("--writeup",), 1),                             # two different runs
]


@pytest.mark.parametrize("plain, intake, rc", SAME_REFUSALS)
def test_the_intake_refuses_what_the_plain_path_refuses_and_sends_nothing(harness, workers_src, tmp_path, plain,
                                                                          intake, rc):
    record = tmp_path / "r.json"
    env = {"WORKERS_SRC": workers_src}
    if rc != 3:
        harness.fresh_ack()
    p = harness.run(*plain, env=env)
    i = harness.run(*INTAKE, "--intake-record", str(record), *intake, env=env)
    assert (p.returncode, i.returncode) == (rc, rc), (p.stderr[-400:], i.stderr[-400:])
    assert not record.exists(), "a refused intake run started the runner"
    assert [c for c in harness.calls() if c[0] in ("curl", "gcloud")] == []


@pytest.mark.parametrize("flag", [("--visuals",), ("--visuals-auto",), ("--short",), ("--format", "drama"),
                                  ("--style", "Storytelling"), ("--motion-clips", "1"), ("--content-rating", "pg"),
                                  ("--end-cta", "like"), ("--source-writeup", "wrt_synthetic")])
def test_a_flag_the_canvas_cannot_send_is_refused_before_anything_is_sent(harness, flag):
    r = harness.run(*INTAKE, *flag, "--dry-run")
    assert r.returncode == 1 and f"--through-intake does not take {flag[0]}" in r.stderr, r.stderr
    assert harness.calls() == []


def test_a_real_intake_run_without_a_record_is_refused_and_the_record_flag_needs_the_intake(harness):
    harness.fresh_ack()
    r = harness.run(*INTAKE, *FREE_OWNER)
    assert r.returncode == 1 and "needs --intake-record" in r.stderr
    r = harness.run("--intake-record", "x.json", "--dry-run")
    assert r.returncode == 1 and "this run has no intake" in r.stderr


def test_an_intake_run_that_cannot_be_priced_is_refused(harness):
    r = harness.run(*INTAKE, "--dry-run", env={"KFU_WORKERS_REPO": "/nonexistent"})
    assert r.returncode == 1 and "its piece cannot be priced" in r.stderr


def test_the_intake_run_creates_through_the_script_and_the_wait_finishes_its_record(harness, workers_src, tmp_path):
    """The whole sending path, against the local api: the script runs the intake, prints the job id the battery greps,
    waits on /status (the curl stub), and its exit trap writes the finished wait into the record."""
    record = tmp_path / "r.json"
    harness.fresh_ack()
    harness.statuses([snap("running"), snap("completed")])
    events = [e if e.get("type") != "brief" else brief_event(product="episode") for e in standard_events()]
    with FakeApi(events=events) as api:
        dry = harness.run(*INTAKE, *FREE_OWNER, "--dry-run", env={"WORKERS_SRC": workers_src, "API_BASE": api.url})
        r = harness.run(*INTAKE, *FREE_OWNER, "--intake-record", str(record), "--wait",
                        env={"WORKERS_SRC": workers_src, "API_BASE": api.url, **NO_PROXY_ENV})
    assert r.returncode == 0, (r.stdout, r.stderr[-1500:])
    assert "job_id=job_test_1" in r.stdout
    rec = json.loads(record.read_text())
    assert rec["outcome"] == "created" and rec["finished"]["gradeable"] is True
    assert rec["finished"]["waited_for"] == "audio" and rec["waits_s"]["begin_to_finished"] is not None
    # The headers the dry run printed for the understanding are the ones the run sent.
    printed = dict(re.findall(r"-H '([^:]+): ([^']*)'", dry.stderr))
    sent = api.requests[1][2]
    for name in ("X-On-Behalf-Of", "X-On-Behalf-Of-Email", "Content-Type", "Accept"):
        assert sent.get(name) == printed[name], name
    assert sent["Authorization"] == "Bearer dummy-test-key"


@pytest.mark.parametrize("stopped_at, slow, outcome, exit_code, said", [
    (vi.UNDERSTAND_PATH, {"understand_takes_s": 2.0}, "told_to_stop", 143, "No job was created"),
    (vi.EXECUTE_PATH, {"execute_takes_s": 2.0}, "created", 8, "job_test_1 WAS created"),
])
@pytest.mark.parametrize("to_all", [False, True], ids=["the script", "its whole group"])
def test_a_script_told_to_stop_buys_nothing_new_and_names_what_it_bought(
        harness, workers_src, tmp_path, stopped_at, slow, outcome, exit_code, said, to_all):
    harness.fresh_ack()
    with FakeApi(**slow) as api:
        proc = subprocess.Popen(
            ["/bin/bash", str(harness.script), *INTAKE, *FREE_OWNER, "--intake-record", str(tmp_path / "r.json")],
            env=harness.env({"WORKERS_SRC": workers_src, "API_BASE": api.url, **NO_PROXY_ENV}),
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            deadline = time.time() + 60
            while f"POST {stopped_at}" not in api.paths() and time.time() < deadline:
                time.sleep(0.05)
            assert f"POST {stopped_at}" in api.paths(), "the run never got there"
            for _again in range(2):   # the second one comes while the script waits for Create's reply
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM) if to_all else proc.send_signal(signal.SIGTERM)
                time.sleep(0.5)
            _out, err = proc.communicate(timeout=20)
        finally:
            if proc.poll() is None:
                proc.kill()
        time.sleep(3.0)   # past the understanding's reply: a runner left alive would press Create by now
        bought = f"POST {vi.EXECUTE_PATH}" in api.paths()
    assert bought == (stopped_at == vi.EXECUTE_PATH), "the piece was bought after the script was stopped"
    record = json.loads((tmp_path / "r.json").read_text())
    assert (record["outcome"], proc.returncode) == (outcome, exit_code) and said in err, err[-1500:]
    assert record["begin_at_utc"] and record["job_id"] == ("job_test_1" if bought else None)


def test_a_shorts_wait_does_not_end_when_only_its_audio_is_done(harness, workers_src, tmp_path):
    record = tmp_path / "r.json"
    harness.fresh_ack()
    harness.statuses([snap("running"), snap("completed")])
    with FakeApi() as api:
        r = harness.run(*INTAKE, *FREE_OWNER, "--intake-record", str(record), "--wait",
                        env={"WORKERS_SRC": workers_src, "API_BASE": api.url, **NO_PROXY_ENV})
    assert r.returncode == 4, (r.stdout, r.stderr[-1500:])
    assert json.loads(record.read_text())["finished"]["waited_for"] == "video"


@pytest.mark.parametrize("execute, rc", [((429, {"detail": "no"}), 1), ((500, {"detail": "error"}), 8)])
def test_the_script_maps_the_runners_outcome_onto_its_exit_classes(harness, workers_src, tmp_path, execute, rc):
    harness.fresh_ack()
    with FakeApi(execute=execute) as api:
        r = harness.run(*INTAKE, *FREE_OWNER, "--intake-record", str(tmp_path / "r.json"),
                        env={"WORKERS_SRC": workers_src, "API_BASE": api.url, **NO_PROXY_ENV})
    assert r.returncode == rc, r.stderr[-800:]
    assert ("MAY exist" in r.stderr) == (rc == 8)


def test_help_documents_the_intake_mode(harness):
    r = harness.run("--help")
    assert r.returncode == 0
    for needle in ("--through-intake", "/v1/create/understand", "/v1/create/execute", "--intake-record",
                   "keeps every recommended", "--on-behalf-of-email", "the ACK"):
        assert needle in r.stdout, needle


def test_the_cost_changelog_records_the_intake_mode():
    sections = (QA / "COST_CHANGELOG.md").read_text().split("\n## ")[1:]
    entry = next((s for s in sections if "`--through-intake`" in s.split("\n", 1)[0]), "")
    assert entry, [s[:60] for s in sections[:3]]
    for needle in ("scripts/verification_intake.py", "scripts/create_verification_job.sh", "medium", "ACK",
                   "Pricing-page implication"):
        assert needle in entry, needle


# ---------------------------------------------------------------------------------------------
# Contract pins: the doors, read from the code that serves them
# ---------------------------------------------------------------------------------------------

def _origin_main(repo: Path, path: str) -> str:
    if not (repo / ".git").exists():
        pytest.skip(f"no checkout at {repo}: SKIPPED, not passed")
    r = subprocess.run(["git", "-C", str(repo), "show", f"origin/main:{path}"], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.fail(f"{path} is not on {repo.name} origin/main: the door this run calls moved ({r.stderr.strip()})")
    return r.stdout


def _model_fields(source: str, model: str) -> set:
    cls = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ClassDef) and n.name == model)
    return {s.target.id for s in cls.body if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)}


def test_every_key_the_run_sends_is_one_the_api_declares():
    """UnderstandRequest forbids an undeclared key (a 422), and ExecuteRequest drops one silently."""
    understand = _origin_main(API_REPO, "src/api/routes/understand.py")
    execute = _origin_main(API_REPO, "src/api/routes/smart_create.py")
    assert f'"{vi.UNDERSTAND_PATH}"' in understand and f'"{vi.ANSWER_PATH}"' in understand
    assert f'"{vi.EXECUTE_PATH}"' in execute
    assert set(vi.understand_body(IDEA, "notes")) <= _model_fields(understand, "UnderstandRequest")
    assert set(vi.answer_body("s", [{"id": "q"}], "me")) <= _model_fields(understand, "AnswerRequest")
    assert set(vi.execute_body("s", tier="low", language="hi-IN", no_music=True)) <= _model_fields(execute, "ExecuteRequest")
    users = _origin_main(API_REPO, "src/api/routes/users.py")
    assert f'"{vi.TRIAL_PATH}"' in users and "exhausted" in _model_fields(users, "FreeTrialStatusResponse")


def test_the_untouched_tier_and_the_free_length_are_the_apis_own():
    tier = _origin_main(API_REPO, "src/api/services/smart_create/quality_tier.py")
    assert re.search(rf'^DEFAULT_QUALITY_TIER = "{vi.UNTOUCHED_TIER}"$', tier, re.M)
    quota = _origin_main(API_REPO, "src/api/services/free_tier_quota.py")
    assert re.search(rf"^MAX_FREE_PREVIEW_DURATION_MIN = {vi.FREE_PREVIEW_MIN}$", quota, re.M)


def test_the_platforms_create_sends_are_the_ones_the_canvas_starts_with():
    src = _origin_main(FRONTEND_REPO, "lib/create/multiFormatPlatforms.ts")
    m = re.search(r"export const DEFAULT_MULTI_FORMATS: string\[\] = \[([^\]]*)\]", src)
    assert m, "DEFAULT_MULTI_FORMATS moved"
    assert tuple(re.findall(r"'([^']+)'", m.group(1))) == vi.CANVAS_PLATFORMS
