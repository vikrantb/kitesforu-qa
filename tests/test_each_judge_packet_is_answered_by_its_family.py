"""Each judging packet is answered by a judge of its own family, through one door per provider.

Every model call here goes through a fake HTTP layer (``requests``' transport adapter is replaced), so the tests see
the exact bytes the code would send and never reach a provider: $0, offline. The judging run is synthetic.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path

import pytest
import requests
from synthetic_eval_fixtures import write_output

from kitesforu_qa import model_replies
from kitesforu_qa.prompt_eval import judging
from kitesforu_qa.prompt_eval.cli import main
from kitesforu_qa.prompt_eval.judge_prices import PriceError, judge_prices
from kitesforu_qa.scorecard import vlm

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import story_judge  # noqa: E402

ROW = "fiction-bedtime-monologue"   # judged by Grace (typical) and Nadia, Aarav (experts)
OPENAI = model_replies.OPENAI_CHAT_URL
PRICES = ["--price-in", "1.0", "--price-out", "2.0"]
FAMILY_OF_URL = {OPENAI: "openai"}


def family_of(url: str) -> str:
    return FAMILY_OF_URL.get(url) or ("google" if "aiplatform.googleapis.com" in url else f"unknown {url}")


def make_run(tmp_path: Path) -> tuple[Path, Path]:
    fixtures = tmp_path / "fixtures"
    for n, arm in enumerate(("arm-one", "arm-two")):
        write_output(fixtures, arm, ROW, "1", [("Narrator", f"The otter yawned, take {n}.")])
    assert main(["packets", "--fixtures", str(fixtures), "--run", "r1", "--row", ROW]) == 0
    return fixtures, fixtures / "judging" / "r1"


def manifest(run_dir: Path) -> list[dict]:
    return json.loads((run_dir / "manifest.json").read_text())


def valid_answer(packet: dict) -> dict:
    labels = [o["label"] for o in packet["outputs"]]
    if packet["judge"]["role"] == "verdict":
        return {"packet_id": packet["packet_id"], "ranking": labels,
                "per_output": [{"label": label, "keep_listening": True} for label in labels]}
    return {"packet_id": packet["packet_id"], "per_output": [{"label": label, "defects": []} for label in labels]}


def sent_packet(url: str, body: dict) -> dict:
    text = body["messages"][1]["content"] if url == OPENAI else body["contents"][0]["parts"][0]["text"]
    return json.loads(text)


def payload(url: str, text: str) -> dict:
    if url == OPENAI:
        return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 100, "completion_tokens": 50}}
    return {"candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 40, "thoughtsTokenCount": 10}}


class FakeModels:
    """The HTTP layer: records every request and answers it with ``respond(url, body, attempt)``."""

    def __init__(self, monkeypatch, respond):
        self.sent: list[tuple[str, dict, dict]] = []
        self.attempts: dict[str, int] = {}
        self._lock = threading.Lock()
        self._respond = respond

        def send(adapter, request, **kwargs):
            body = json.loads(request.body)
            with self._lock:
                self.sent.append((request.url, dict(request.headers), body))
                key = self._attempt_key(request.url, body)
                self.attempts[key] = self.attempts.get(key, 0) + 1
                attempt = self.attempts[key]
            status, reply = self._respond(request.url, body, attempt)
            response = requests.Response()
            response.status_code = status
            response._content = (reply if isinstance(reply, str) else json.dumps(reply)).encode()
            response.encoding = "utf-8"
            response.url = request.url
            response.request = request
            return response

        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)

    @staticmethod
    def _attempt_key(url: str, body: dict) -> str:
        """The nth time one packet is asked (a retry's body differs from the first ask's); any other request is
        keyed by its whole body."""
        try:
            return f"{url} {sent_packet(url, body)['packet_id']}"
        except (KeyError, IndexError, TypeError, ValueError):
            return json.dumps(body, sort_keys=True)

    def packet_ids(self) -> list[str]:
        return sorted(sent_packet(url, body)["packet_id"] for url, _, body in self.sent)


def judge_replies(make_text):
    """A judge model that answers every packet with ``make_text(packet, attempt)``."""
    return lambda url, body, attempt: (200, payload(url, make_text(sent_packet(url, body), attempt)))


@pytest.fixture
def credentials(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-credential")
    monkeypatch.setattr(judging, "gcloud_access_token", lambda: "test-gcloud-credential")


def judge(fixtures: Path, family: str, *extra: str) -> int:
    return main(["judge", "--fixtures", str(fixtures), "--run", "r1", "--family", family, *PRICES, *extra])


def test_each_family_answers_its_own_packets_under_their_own_ids(tmp_path, monkeypatch, credentials, capsys):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(lambda packet, attempt: json.dumps(valid_answer(packet))))
    lines = manifest(run_dir)
    assert {line["family"] for line in lines} == {"anthropic", "openai", "google"}, "one manifest, every family"

    assert judge(fixtures, "openai") == 0
    assert judge(fixtures, "google") == 0

    want = {line["packet_id"]: line["family"] for line in lines if line["family"] != "anthropic"}
    assert len(want) == 12
    answers = {p.stem: json.loads(p.read_text()) for p in (run_dir / "answers").glob("*.json")}
    assert set(answers) == set(want), "exactly the openai and google packets are answered"
    for packet_id, answer in answers.items():
        assert answer["packet_id"] == packet_id
        assert answer["judged_by"]["family"] == want[packet_id]
    assert sorted(fake.packet_ids()) == sorted(want), "each packet was asked once"
    assert all(family_of(url) == want[sent_packet(url, body)["packet_id"]] for url, _, body in fake.sent)
    assert {answer["judged_by"]["model"] for answer in answers.values()} == set(judging.DEFAULT_MODELS.values())

    capsys.readouterr()
    assert main(["unblind", "--fixtures", str(fixtures), "--run", "r1"]) == 0
    report = json.loads((run_dir / "report.json").read_text())
    assert report["n"]["answered"] == 12 and report["n"]["unanswered"] == 6, "unblind accepts every written answer"


def test_an_answer_on_disk_is_kept_and_never_asked_again(tmp_path, monkeypatch, credentials):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(lambda packet, attempt: json.dumps(valid_answer(packet))))
    openai_ids = [line["packet_id"] for line in manifest(run_dir) if line["family"] == "openai"]
    kept = run_dir / "answers" / f"{openai_ids[0]}.json"
    kept.write_text('{"an answer written before": "this run"}')

    assert judge(fixtures, "openai") == 0
    assert kept.read_text() == '{"an answer written before": "this run"}'
    assert fake.packet_ids() == sorted(openai_ids[1:]), "the answered packet was not asked"

    fake.sent.clear()
    assert judge(fixtures, "openai") == 0
    assert fake.sent == [], "a second run asks nothing"


@pytest.mark.parametrize("family", ["openai", "google"])
def test_a_refused_reply_is_asked_once_more(tmp_path, monkeypatch, credentials, family):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(
        lambda packet, attempt: "I liked them all." if attempt == 1 else json.dumps(valid_answer(packet))))
    ids = [line["packet_id"] for line in manifest(run_dir) if line["family"] == family]

    assert judge(fixtures, family) == 0
    assert sorted(p.stem for p in (run_dir / "answers").glob("*.json")) == sorted(ids)
    assert len(fake.sent) == 2 * len(ids), "one refused reply and one accepted reply per packet"


def _a_pair_inside_a_list(packet: dict) -> str:
    """The reply gemini-2.5-flash gave a real Dev packet twice at temperature 0: a key-value pair inside a list."""
    text = json.dumps(valid_answer(packet))
    return text.replace('"per_output": [', '"per_output": ["the line": "why I got lost", ', 1)


@pytest.mark.parametrize("family", ["openai", "google"])
def test_a_retry_shows_the_judge_its_refused_reply_and_why(tmp_path, monkeypatch, credentials, family):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(
        lambda packet, attempt: _a_pair_inside_a_list(packet) if attempt == 1 else json.dumps(valid_answer(packet))))
    ids = [line["packet_id"] for line in manifest(run_dir) if line["family"] == family]

    assert judge(fixtures, family) == 0
    assert sorted(p.stem for p in (run_dir / "answers").glob("*.json")) == sorted(ids)
    retries = [body for url, _, body in fake.sent if len(body.get("messages") or body.get("contents")) > 2]
    assert len(retries) == len(ids), "every packet was asked again, once"
    for body in retries:
        if family == "openai":
            mine, why = body["messages"][2], body["messages"][3]
            assert mine["role"] == "assistant" and '"the line": "why I got lost"' in mine["content"]
            assert why["role"] == "user" and "refused: the reply is not one JSON object (JSON error:" in why["content"]
        else:
            mine, why = body["contents"][1], body["contents"][2]
            assert mine["role"] == "model" and '"the line": "why I got lost"' in mine["parts"][0]["text"]
            assert why["role"] == "user" and "refused: the reply is not one JSON object (JSON error:" in why["parts"][0]["text"]


def _missing_a_label(packet: dict) -> str:
    answer = valid_answer(packet)
    answer["per_output"] = answer["per_output"][:-1]
    return json.dumps(answer)


def _label_as_a_list(packet: dict) -> str:
    answer = valid_answer(packet)
    answer["per_output"][0]["label"] = [answer["per_output"][0]["label"]]
    return json.dumps(answer)


@pytest.mark.parametrize("bad", [lambda packet: "not json at all", _missing_a_label, _label_as_a_list,
                                 lambda packet: json.dumps([valid_answer(packet)])],
                         ids=["prose", "a-label-missing", "a-label-as-a-list", "a-list-not-an-object"])
def test_a_reply_refused_twice_is_unanswered_and_never_written(tmp_path, monkeypatch, credentials, capsys, bad):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(lambda packet, attempt: bad(packet)))
    ids = [line["packet_id"] for line in manifest(run_dir) if line["family"] == "openai"]

    capsys.readouterr()
    assert judge(fixtures, "openai") == 1
    out = capsys.readouterr().out
    assert list((run_dir / "answers").iterdir()) == [], "a refused reply is never written"
    assert len(fake.sent) == 2 * len(ids), "asked twice, never a third time"
    assert f"answered 0, unanswered {len(ids)}" in out
    assert f"calls {2 * len(ids)}, tokens in {200 * len(ids):,} out {100 * len(ids):,}" in out


def test_a_failed_call_counts_as_an_attempt(tmp_path, monkeypatch, credentials, capsys):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, lambda url, body, attempt: (
        (500, {"error": "unavailable"}) if attempt == 1 else (200, payload(url, json.dumps(valid_answer(
            sent_packet(url, body))))))
    )
    assert judge(fixtures, "google") == 0
    google = [line for line in manifest(run_dir) if line["family"] == "google"]
    assert len(fake.sent) == 2 * len(google)
    assert len(list((run_dir / "answers").glob("*.json"))) == len(google)


def _billed_payload(url: str, body: dict, text: str, tokens_out: int) -> tuple[dict, int, int]:
    """A 200 reply carrying ``text`` and the usage a provider bills for it: the request's text at
    ``CHARS_PER_TOKEN`` characters a token in, ``tokens_out`` out (as Gemini thoughts, which bill as output)."""
    if url == OPENAI:
        chars = sum(len(m["content"]) for m in body["messages"])
        tokens_in = math.ceil(chars / judging.CHARS_PER_TOKEN)
        return ({"choices": [{"message": {"content": text}}],
                 "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out}}, tokens_in, tokens_out)
    chars = sum(len(p["text"]) for turn in body["contents"] for p in turn["parts"])
    chars += sum(len(p["text"]) for p in (body.get("systemInstruction") or {}).get("parts", []))
    tokens_in = math.ceil(chars / judging.CHARS_PER_TOKEN)
    return ({"candidates": [{"content": {"parts": [{"text": text}] if text else []}}],
             "usageMetadata": {"promptTokenCount": tokens_in, "candidatesTokenCount": 0,
                               "thoughtsTokenCount": tokens_out}}, tokens_in, tokens_out)


@pytest.mark.parametrize("family", ["openai", "google"])
def test_the_refused_ceiling_holds_when_every_reply_fills_the_cap_and_is_refused(tmp_path, monkeypatch, credentials,
                                                                                 capsys, family):
    """The dry run's "if every reply is refused" $ is a ceiling: the retry resends the refused reply, so a reply that
    fills the output cap and is refused twice bills more input than two first asks."""
    fixtures, run_dir = make_run(tmp_path)
    capsys.readouterr()
    assert judge(fixtures, family, "--dry-run") == 0
    ceiling = float(re.search(r"and \$([0-9.]+) if every (?:first )?reply is refused", capsys.readouterr().out).group(1))

    prose_at_the_cap = "x" * (judging.MAX_ANSWER_TOKENS * judging.CHARS_PER_TOKEN)
    billed: list[tuple[int, int]] = []

    def respond(url, body, attempt):
        reply, tokens_in, tokens_out = _billed_payload(url, body, prose_at_the_cap, judging.MAX_ANSWER_TOKENS)
        billed.append((tokens_in, tokens_out))
        return 200, reply

    FakeModels(monkeypatch, respond)
    assert judge(fixtures, family) == 1, "every reply is prose, so every packet is unanswered"
    n = len([line for line in manifest(run_dir) if line["family"] == family])
    assert len(billed) == judging.ATTEMPTS * n
    spent = sum(tokens_in * 1.0 + tokens_out * 2.0 for tokens_in, tokens_out in billed) / 1_000_000  # PRICES
    assert spent <= ceiling, f"billed ${spent:.4f} over the printed ceiling ${ceiling:.4f}"


@pytest.mark.parametrize("family", ["openai", "google"])
def test_a_billed_reply_with_no_text_is_counted_in_the_spend_line(tmp_path, monkeypatch, credentials, capsys, family):
    """A reasoning model that spends its whole cap thinking answers HTTP 200 with usage and no text: it is billed, so
    its tokens are in the outcome's $."""
    fixtures, run_dir = make_run(tmp_path)

    def respond(url, body, attempt):
        reply, _, _ = _billed_payload(url, body, "", judging.MAX_ANSWER_TOKENS)
        reply.get("usage", {})["prompt_tokens"] = 100
        reply.get("usageMetadata", {})["promptTokenCount"] = 100
        return 200, reply

    FakeModels(monkeypatch, respond)
    capsys.readouterr()
    assert judge(fixtures, family) == 1
    out = capsys.readouterr().out
    calls = judging.ATTEMPTS * len([line for line in manifest(run_dir) if line["family"] == family])
    usd = (100 * calls * 1.0 + judging.MAX_ANSWER_TOKENS * calls * 2.0) / 1_000_000
    assert (f"calls {calls}, tokens in {100 * calls:,} out {judging.MAX_ANSWER_TOKENS * calls:,} -> ${usd:.4f}"
            in out), out
    assert "unknown" not in out


def test_a_call_with_no_answer_is_named_as_tokens_unknown(tmp_path, monkeypatch, credentials, capsys):
    """A timeout may have been billed and reports no usage: the outcome says so rather than pricing it at $0."""
    fixtures, run_dir = make_run(tmp_path)

    def time_out(adapter, request, **kwargs):
        raise requests.exceptions.ReadTimeout("synthetic timeout")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", time_out)
    capsys.readouterr()
    assert judge(fixtures, "openai") == 1
    out = capsys.readouterr().out
    calls = judging.ATTEMPTS * len([line for line in manifest(run_dir) if line["family"] == "openai"])
    assert f"calls {calls}, tokens in 0 out 0 -> $0.0000 at the prices above, plus {calls} call(s) whose tokens are " \
           "unknown" in out, out
    assert "2 call(s) tokens unknown" in out


def _workers_checkout_for_prices() -> Path:
    """The kitesforu-workers checkout whose ``origin/main`` prices the judges: ``KFU_WORKERS_REPO``, else the sibling
    checkout. SKIP only when neither exists; FAIL when the variable names a path that is not a checkout."""
    explicit = os.environ.get("KFU_WORKERS_REPO")
    repo = Path(explicit) if explicit else REPO_ROOT.parent / "kitesforu-workers"
    if not (repo / ".git").exists():
        if explicit:
            pytest.fail(f"KFU_WORKERS_REPO={explicit} is not a git checkout")
        pytest.skip("no kitesforu-workers checkout beside this one (set KFU_WORKERS_REPO): SKIPPED, not passed")
    return repo


@pytest.mark.parametrize("family", judging.API_FAMILIES)
def test_each_default_judge_is_one_the_producer_prices_and_has_not_retired(family):
    """A default the workers' catalog retired cannot be priced, so its --dry-run prints no ceiling at all."""
    prices = judge_prices(judging.DEFAULT_MODELS[family], workers_repo=_workers_checkout_for_prices())
    row = re.search(r"row enabled=(\w*), eol_date=([0-9-]+|none)", prices.input.source)
    assert row, prices.input.source
    enabled, eol = row.groups()
    assert enabled == "true", prices.input.source
    assert eol == "none" or date.fromisoformat(eol) > date.today(), prices.input.source


def test_a_dry_run_sends_nothing(tmp_path, monkeypatch, capsys):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(lambda packet, attempt: json.dumps(valid_answer(packet))))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def no_token():
        raise AssertionError("a dry run fetched a gcloud token")

    monkeypatch.setattr(judging, "gcloud_access_token", no_token)
    for family in ("openai", "google"):
        capsys.readouterr()
        assert judge(fixtures, family, "--dry-run") == 0
        out = capsys.readouterr().out
        assert "dry run, nothing sent: 6 call(s)" in out
        assert "price in  $1.00 per 1M tokens: --price-in" in out
        assert f"output at most {6 * judging.MAX_ANSWER_TOKENS:,} tokens" in out
    assert fake.sent == []
    assert list((run_dir / "answers").iterdir()) == []


def test_the_persona_file_and_the_packet_are_the_only_content_sent(tmp_path, monkeypatch, credentials):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(lambda packet, attempt: json.dumps(valid_answer(packet))))
    assert judge(fixtures, "openai") == 0
    assert judge(fixtures, "google") == 0
    files = {line["packet_id"]: line for line in manifest(run_dir)}
    personas = {name: (REPO_ROOT / "hero_users" / "personas" / f).read_text() for name, f in
                (("Grace", "grace-bedtime-parent.yaml"), ("Nadia", "nadia-story-listener.yaml"),
                 ("Aarav", "aarav-audio.yaml"))}

    assert len(fake.sent) == 12
    for url, headers, body in fake.sent:
        line = files[sent_packet(url, body)["packet_id"]]
        persona, packet = personas[line["persona"]], (run_dir / line["file"]).read_text()
        if url == OPENAI:
            assert body["messages"] == [{"role": "system", "content": persona}, {"role": "user", "content": packet}]
            assert set(body) == {"model", "messages", "max_completion_tokens", "response_format"}
        else:
            assert body["systemInstruction"] == {"parts": [{"text": persona}]}
            assert body["contents"] == [{"role": "user", "parts": [{"text": packet}]}]
            assert set(body) == {"contents", "generationConfig", "systemInstruction"}
            assert set(body["generationConfig"]) == {"maxOutputTokens", "temperature", "responseMimeType"}
        assert "credential" not in url and headers["Authorization"].startswith("Bearer test-")
        assert "arm-one" not in json.dumps(body) and "arm-two" not in json.dumps(body), "the key never rides along"


def test_the_anthropic_family_gets_briefs_not_calls(tmp_path, monkeypatch, credentials, capsys):
    fixtures, run_dir = make_run(tmp_path)
    fake = FakeModels(monkeypatch, judge_replies(lambda packet, attempt: json.dumps(valid_answer(packet))))
    assert judge(fixtures, "anthropic") == 1
    assert "--emit-briefs" in capsys.readouterr().err
    assert judge(fixtures, "anthropic", "--emit-briefs", str(REPO_ROOT / "briefs")) == 1, "a public brief is refused"
    assert not (REPO_ROOT / "briefs").exists()
    assert judge(fixtures, "openai", "--emit-briefs", str(tmp_path / "briefs")) == 1

    anthropic = [line for line in manifest(run_dir) if line["family"] == "anthropic"]
    (run_dir / "answers" / f"{anthropic[0]['packet_id']}.json").write_text("{}")
    briefs = tmp_path / "briefs"
    assert judge(fixtures, "anthropic", "--emit-briefs", str(briefs)) == 0
    assert sorted(p.stem for p in briefs.iterdir()) == sorted(line["packet_id"] for line in anthropic[1:])
    for line in anthropic[1:]:
        brief = (briefs / f"{line['packet_id']}.md").read_text()
        assert (run_dir / line["file"]).read_text().rstrip("\n") in brief
        assert judging.persona_file(line["persona"]).read_text().rstrip("\n") in brief
        assert str((run_dir / "answers" / f"{line['packet_id']}.json").resolve()) in brief
        assert "arm-one" not in brief and "key.json" in brief
    assert fake.sent == []


def test_a_persona_is_found_by_its_name_once():
    assert judging.persona_file("Grace").name == "grace-bedtime-parent.yaml"
    with pytest.raises(judging.JudgingError, match="0 persona files"):
        judging.persona_file("Nobody At All")


def test_story_judge_sends_the_request_it_always_sent(monkeypatch, capsys):
    monkeypatch.setattr(model_replies, "gcloud_access_token", lambda: "test-gcloud-credential")
    fake = FakeModels(monkeypatch, lambda url, body, attempt: (200, payload(url, '```json\n{"overall": 4}\n```')))
    assert story_judge.call_judge("judge this", "gemini-x") == {"overall": 4}
    (url, headers, body), = fake.sent
    assert url == ("https://us-central1-aiplatform.googleapis.com/v1/projects/kitesforu-dev/locations/us-central1"
                   "/publishers/google/models/gemini-x:generateContent")
    assert body == {"contents": [{"role": "user", "parts": [{"text": "judge this"}]}],
                    "generationConfig": {"maxOutputTokens": 8000, "temperature": 0}}
    assert headers["Authorization"] == "Bearer test-gcloud-credential"

    FakeModels(monkeypatch, lambda url, body, attempt: (500, "backend down"))
    capsys.readouterr()
    assert story_judge.call_judge("judge this", "gemini-x") is None
    assert "judge HTTP 500: backend down" in capsys.readouterr().err


def test_story_judge_asks_an_openai_judge_through_the_openai_door(monkeypatch):
    """The judge chosen for a script a Google model wrote: the request goes to OpenAI, with the Gemini path's cap."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-credential")
    fake = FakeModels(monkeypatch, lambda url, body, attempt: (200, payload(url, '{"overall": 3}')))
    assert story_judge.call_judge("judge this, as JSON", "gpt-5.4-mini") == {"overall": 3}
    (url, headers, body), = fake.sent
    assert url == OPENAI and headers["Authorization"] == "Bearer test-openai-credential"
    assert body == {"model": "gpt-5.4-mini", "messages": [{"role": "user", "content": "judge this, as JSON"}],
                    "max_completion_tokens": 8000, "response_format": {"type": "json_object"}}


def test_the_vlm_openai_leg_goes_through_the_one_openai_door(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-credential")
    image = tmp_path / "frame.png"
    image.write_bytes(b"not-really-a-png")
    fake = FakeModels(monkeypatch, lambda url, body, attempt: (200, payload(
        url, '{"verdict": "photo", "confidence": 0.9, "reason": "sensor noise"}')))
    assert vlm._openai_ready() is True
    assert vlm._call_openai(str(image)) == ("photo", 0.9, "sensor noise")
    (url, headers, body), = fake.sent
    assert url == OPENAI and headers["Authorization"] == "Bearer test-openai-credential"
    assert (body["model"], body["max_completion_tokens"], body["temperature"]) == ("gpt-4o-mini", 200, 0.0)
    text, picture = body["messages"][0]["content"]
    assert text == {"type": "text", "text": vlm._VERDICT_INSTRUCTION}
    assert picture["image_url"] == {"url": "data:image/png;base64," + base64.b64encode(b"not-really-a-png").decode(),
                                    "detail": "low"}


def _workers_checkout(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "workers"
    (repo / "config").mkdir(parents=True)
    (repo / "src" / "workers" / "common").mkdir(parents=True)
    (repo / "config" / "model_catalog.csv").write_text(
        "model_id,provider,cost_per_unit,unit_description,enabled,eol_date,price_verified,price_source_url\n"
        "judge-model,OPENAI,0.75,per 1M input tokens,true,,2026-09-07,https://example.invalid/pricing\n"
        "voice-model,OPENAI,15.0,per 1M characters,true,,,\n")
    (repo / "src" / "workers" / "common" / "pricing.py").write_text(
        "from typing import Dict\n_LLM_OUTPUT_PER_MILLION: Dict[str, float] = {\n    # a comment\n"
        "    \"judge-model\": 4.50, \"other\": 1.0,\n}\n")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c",
           "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "prices"], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", sha], check=True)
    return repo, sha


def test_prices_come_from_the_workers_catalog_and_output_table(tmp_path):
    repo, sha = _workers_checkout(tmp_path)
    prices = judge_prices("judge-model", workers_repo=repo)
    assert (prices.input.usd_per_million, prices.output.usd_per_million) == (0.75, 4.50)
    assert f"config/model_catalog.csv @ {sha[:12]}" in prices.input.source and "price_verified 2026-09-07" in \
        prices.input.source
    assert f"pricing.py @ {sha[:12]} _LLM_OUTPUT_PER_MILLION" in prices.output.source
    assert prices.usd(1_000_000, 1_000_000) == pytest.approx(5.25)
    assert judge_prices("judge-model", workers_repo=repo, price_out=9.0).output.source == "--price-out"
    with pytest.raises(PriceError, match="pass --price-in$"):
        judge_prices("other", workers_repo=repo)
    with pytest.raises(PriceError, match="pass --price-in and --price-out"):
        judge_prices("voice-model", workers_repo=repo)
    with pytest.raises(PriceError, match="--workers-repo"):
        judge_prices("judge-model", workers_repo=None)
    assert judge_prices("unpriced", workers_repo=None, price_in=1.0, price_out=2.0).usd(10, 10) == pytest.approx(3e-5)
