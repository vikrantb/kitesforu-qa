"""One model's reply to one request, with the tokens it billed.

Two doors, each the one place this repo calls that provider for text: a Gemini model on Vertex AI, authorised by the
caller's gcloud token (``scripts/story_judge.py``, the prompt eval's google judges), and an OpenAI chat model,
authorised by ``OPENAI_API_KEY`` (``scorecard/vlm.py``'s OpenAI leg, the prompt eval's openai judges). Both go
through ``requests``, a declared dependency, and put the credential in a header, never in the URL. A failed call
raises :class:`ModelCallError`, whose message holds the HTTP status and the start of the body, never the credential;
the caller owns any retry.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any

import requests

VERTEX_PROJECT = "kitesforu-dev"
VERTEX_LOCATION = "us-central1"
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"


class ModelCallError(RuntimeError):
    """A model call that returned no usable reply: no credential, an HTTP error, or a body with no text.

    ``tokens_in`` / ``tokens_out`` are what the provider billed for the failed call: the body's usage when it answered
    with no text (a reasoning model that spent its whole cap thinking is billed for it), 0 when it answered an HTTP
    error or was never called, and None when no usage came back with an answer that may have been billed (a timeout,
    a body that is not JSON)."""

    def __init__(self, message: str, *, tokens_in: int | None = 0, tokens_out: int | None = 0):
        super().__init__(message)
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out

    @property
    def tokens_unknown(self) -> bool:
        return self.tokens_in is None or self.tokens_out is None


@dataclass(frozen=True)
class ModelReply:
    """The reply's text and the tokens the provider counted for it (thinking tokens are billed as output)."""

    text: str
    tokens_in: int
    tokens_out: int


def gcloud_access_token() -> str:
    """The caller's gcloud access token, for Vertex AI."""
    try:
        token = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True,
                               timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ModelCallError(f"gcloud auth print-access-token failed ({type(exc).__name__})") from exc
    if not token:
        raise ModelCallError("gcloud auth print-access-token gave no token: run `gcloud auth login`")
    return token


def openai_api_key() -> str:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise ModelCallError("OPENAI_API_KEY is not set")
    return key


def _post(url: str, credential: str, body: dict, timeout: float) -> dict:
    try:
        r = requests.post(url, headers={"Authorization": f"Bearer {credential}", "Content-Type": "application/json"},
                          json=body, timeout=timeout)
    except requests.RequestException as exc:
        raise ModelCallError(f"HTTP request failed ({type(exc).__name__})", tokens_in=None, tokens_out=None) from exc
    if r.status_code != 200:
        raise ModelCallError(f"HTTP {r.status_code}: {r.text[:200]}")
    try:
        return r.json()
    except ValueError as exc:
        raise ModelCallError(f"returned a body that is not JSON: {r.text[:200]}", tokens_in=None,
                             tokens_out=None) from exc


def vertex_gemini_reply(prompt: str, model: str, *, system: str | None = None, max_output_tokens: int = 8000,
                        temperature: float = 0, json_reply: bool = False, timeout: float = 240,
                        token: str | None = None, earlier_turns: list[dict] | None = None) -> ModelReply:
    """Gemini ``model``'s reply to ``prompt`` on Vertex AI. ``system`` becomes the system instruction; ``json_reply``
    asks for a JSON body; ``earlier_turns`` (Vertex ``contents`` entries) come before ``prompt``. Without any of them,
    the request is the one ``story_judge.py`` has always sent."""
    url = (f"https://{VERTEX_LOCATION}-aiplatform.googleapis.com/v1/projects/{VERTEX_PROJECT}"
           f"/locations/{VERTEX_LOCATION}/publishers/google/models/{model}:generateContent")
    body: dict[str, Any] = {
        "contents": [*(earlier_turns or []), {"role": "user", "parts": [{"text": prompt}]}],
        # temperature 0 — a critic that returns a different verdict each run is not a measurement.
        "generationConfig": {"maxOutputTokens": max_output_tokens, "temperature": temperature},
    }
    if system is not None:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_reply:
        body["generationConfig"]["responseMimeType"] = "application/json"
    data = _post(url, token or gcloud_access_token(), body, timeout)
    try:
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(p["text"] for p in parts if isinstance(p, dict) and "text" in p and not p.get("thought"))
    except (KeyError, IndexError, TypeError):
        text = ""
    usage = (data.get("usageMetadata") if isinstance(data, dict) else None) or {}
    tokens_in = int(usage.get("promptTokenCount") or 0)
    tokens_out = int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
    if not text:
        raise ModelCallError(f"returned no text: {str(data)[:200]}", tokens_in=tokens_in, tokens_out=tokens_out)
    return ModelReply(text=text, tokens_in=tokens_in, tokens_out=tokens_out)


def openai_chat_reply(messages: list[dict], model: str, *, max_completion_tokens: int,
                      temperature: float | None = None, json_reply: bool = False, timeout: float = 240,
                      api_key: str | None = None) -> ModelReply:
    """OpenAI chat ``model``'s reply to ``messages``. ``temperature`` None leaves the model's default, the only one
    the reasoning families (gpt-5 on, the o-series) accept; ``json_reply`` asks for one JSON object."""
    body: dict[str, Any] = {"model": model, "messages": messages, "max_completion_tokens": max_completion_tokens}
    if temperature is not None:
        body["temperature"] = temperature
    if json_reply:
        body["response_format"] = {"type": "json_object"}
    data = _post(OPENAI_CHAT_URL, api_key or openai_api_key(), body, timeout)
    try:
        text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        text = ""
    usage = (data.get("usage") if isinstance(data, dict) else None) or {}
    tokens_in, tokens_out = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    if not text:
        raise ModelCallError(f"returned no text: {str(data)[:200]}", tokens_in=tokens_in, tokens_out=tokens_out)
    return ModelReply(text=text, tokens_in=tokens_in, tokens_out=tokens_out)


def parse_json_reply(text: str) -> Any | None:
    """The JSON a model replied with, tolerating a markdown fence or prose around one object; None when there is
    none."""
    txt = text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-z]*\n?|```$", "", txt, flags=re.M).strip()
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return None
