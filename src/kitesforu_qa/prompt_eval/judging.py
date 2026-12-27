"""Puts each unanswered packet of a judging run before a judge of the packet's family: a model call, or a brief.

A judge model is sent two texts and nothing else: its persona file (``hero_users/personas/*.yaml`` in this checkout,
found by its ``name:``) as the system text, and its packet file exactly as written. A restatement labeller is not a
persona: its system text is :data:`.restatement.LABELLER_ROLE`, and the definition it applies is in its packet. A
reply is written to ``answers/<packet_id>.json`` only when ``unblind`` would accept it for that packet; a refused
reply or a failed call is asked once more, then the packet is counted unanswered and nothing is written. An answer
already on disk is never asked again. The anthropic family is not called through an API here: :func:`write_briefs`
writes one self-contained brief per unanswered packet, for an in-session agent.
"""
from __future__ import annotations

import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..model_replies import (
    ModelCallError,
    ModelReply,
    gcloud_access_token,
    openai_api_key,
    openai_chat_reply,
    parse_json_reply,
    vertex_gemini_reply,
)
from . import restatement
from .judge_prices import JudgePrices
from .length_budget import word_count
from .packets import RESTATEMENT
from .unblind import AnswerError, unblind_answers

API_FAMILIES = ("openai", "google")
#: Each is a model the workers' catalog prices and has not retired (rule 01: an eol_date drops a row).
DEFAULT_MODELS = {"openai": "gpt-5.4-mini", "google": "gemini-3.5-flash-lite"}
#: A verdict on every output, plus the thinking tokens a reasoning model bills inside the same cap.
MAX_ANSWER_TOKENS = 16000
CALL_TIMEOUT_S = 300
#: A refused reply or a failed call is asked once more, never a third time.
ATTEMPTS = 2
#: The dry run's input estimate only; a real run counts the tokens the provider reports.
CHARS_PER_TOKEN = 4
#: A retry's correction quotes at most this much of why the reply was refused, so what a retry adds to the first
#: ask's input is bounded: the refused reply (at most the output cap) and the correction.
REFUSAL_QUOTE_CHARS = 800
REPO_ROOT = Path(__file__).resolve().parents[3]
PERSONAS_DIR = REPO_ROOT / "hero_users" / "personas"

BRIEF = """You are one judge in a blind evaluation. Everything you need is in this brief: read no file, and never \
open the judging run's key.json, manifest.json or any other packet.

{who} ({persona_path}):

{persona_text}

Judge this packet ({packet_id}) as that person, following its instructions:

{packet_text}

Write your answer, one JSON object in the packet's answer_shape and nothing else, to this file, and write no other \
file:
{answer_path}
"""


class JudgingError(ValueError):
    """A judging run that cannot be put before its judges."""


@dataclass(frozen=True)
class PendingPacket:
    """A packet with no answer yet, and the two texts its judge is given."""

    packet_id: str
    persona_path: Path
    persona_text: str
    packet_text: str
    packet: dict

    @property
    def is_labeller(self) -> bool:
        return self.packet["judge"]["role"] == RESTATEMENT

    @property
    def characters(self) -> int:
        return len(self.persona_text) + len(self.packet_text)


@dataclass(frozen=True)
class Asked:
    """One packet's outcome: answered when ``refusal`` is None, else why nothing was written. ``tokens_in`` and
    ``tokens_out`` count every call the provider reported usage for, a failed one included; ``calls_unmetered`` are
    calls that got no usage back with an answer that may have been billed (a timeout)."""

    packet_id: str
    calls: int
    tokens_in: int
    tokens_out: int
    refusal: str | None
    calls_unmetered: int = 0


def persona_file(name: str, personas_dir: Path = PERSONAS_DIR) -> Path:
    """The one persona file whose ``name:`` is ``name``."""
    found = []
    for path in sorted(Path(personas_dir).glob("*.yaml")):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise JudgingError(f"{path}: not a readable persona file ({exc})") from exc
        if isinstance(doc, dict) and doc.get("name") == name:
            found.append(path)
    if len(found) != 1:
        raise JudgingError(f"{len(found)} persona files in {personas_dir} carry name: {name!r}; a judge needs one")
    return found[0]


def answer_path(run_dir: Path, packet_id: str) -> Path:
    return Path(run_dir) / "answers" / f"{packet_id}.json"


def family_lines(run_dir: Path, family: str) -> list[dict]:
    """The manifest lines a judge of ``family`` reads, in manifest order."""
    path = Path(run_dir) / "manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JudgingError(f"{path}: not a readable manifest ({exc})") from exc
    return [line for line in manifest if line.get("family") == family]


def pending_packets(run_dir: Path, lines: list[dict], personas_dir: Path = PERSONAS_DIR) -> list[PendingPacket]:
    """The packets of ``lines`` with no answer on disk, each with its persona file's text and its own."""
    run_dir = Path(run_dir)
    personas: dict[str, Path] = {}
    pending = []
    for line in lines:
        packet_id = line["packet_id"]
        if answer_path(run_dir, packet_id).exists():
            continue
        try:
            packet_text = (run_dir / line["file"]).read_text(encoding="utf-8")
            packet = json.loads(packet_text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise JudgingError(f"{line['file']}: not a readable packet ({exc})") from exc
        if packet.get("packet_id") != packet_id or (packet.get("judge") or {}).get("persona") != line["persona"]:
            raise JudgingError(f"{line['file']} is not the packet the manifest names for {packet_id}")
        if line.get("role") == RESTATEMENT:
            pending.append(PendingPacket(packet_id, Path(restatement.__file__), restatement.LABELLER_ROLE,
                                         packet_text, packet))
            continue
        if line["persona"] not in personas:
            personas[line["persona"]] = persona_file(line["persona"], personas_dir)
        persona = personas[line["persona"]]
        pending.append(PendingPacket(packet_id, persona, persona.read_text(encoding="utf-8"), packet_text, packet))
    return pending


def answer_refusal(answer: object, packet: dict) -> str | None:
    """Why ``unblind`` would refuse ``answer`` to ``packet``, or None when it would accept it.

    It is unblind's own check, on a key holding this packet alone with its labels and role: an answer's shape does
    not depend on which arm is behind a label, so the run's key is never read here."""
    if not isinstance(answer, dict):
        return "the reply is not one JSON object"
    labels = {output["label"]: {"arm": "", "sample": "",
                                **({"turn_words": [word_count(t["text"]) for t in output["turns"]]}
                                   if "turns" in output else {})}
              for output in packet["outputs"]}
    key = {"packets": {packet["packet_id"]: {"labels": labels, "role": packet["judge"]["role"], "row": "",
                                              "persona": packet["judge"]["persona"], "family": ""}}}
    try:
        unblind_answers(key, [answer])
    except AnswerError as exc:
        return str(exc)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        # A reply shaped in a way unblind never anticipated is refused like any other, so one odd reply cannot stop
        # the run before it reports what it spent.
        return f"{packet['packet_id']}: {type(exc).__name__} reading the answer: {exc}"
    return None


def refusal_correction(refusal: str, reply_text: str) -> str:
    """What a retry tells the judge about its refused reply. At temperature 0 the same request returns the same
    reply, so a retry that does not say what was wrong can never be accepted."""
    detail = ""
    try:
        json.loads(reply_text.strip())
    except json.JSONDecodeError as exc:
        detail = f" (JSON error: {exc})"
    why = f"{refusal}{detail}"[:REFUSAL_QUOTE_CHARS]
    return (f"Your reply above was refused: {why}. Reply again with exactly one valid JSON object in the "
            "packet's answer_shape, and nothing else. Every list holds plain strings: quote a line and say why inside "
            "one string.")


def retry_added_tokens() -> int:
    """The most input tokens a retry adds to the first ask's: the refused reply, which is at most the output cap, and
    the correction (characters / :data:`CHARS_PER_TOKEN`)."""
    return MAX_ANSWER_TOKENS + math.ceil((len(refusal_correction("", "{}")) + REFUSAL_QUOTE_CHARS) / CHARS_PER_TOKEN)


def _reply(family: str, model: str, pending: PendingPacket, credential: str,
           refused: tuple[str, str] | None = None) -> ModelReply:
    """``refused`` is (the refused reply's text, why it was refused): a retry shows the judge its own reply and the
    reason as the next turn, after the persona and the packet."""
    correction = refusal_correction(refused[1], refused[0]) if refused else None
    if family == "openai":
        messages = [{"role": "system", "content": pending.persona_text},
                    {"role": "user", "content": pending.packet_text}]
        if refused:
            messages += [{"role": "assistant", "content": refused[0]}, {"role": "user", "content": correction}]
        return openai_chat_reply(messages, model, max_completion_tokens=MAX_ANSWER_TOKENS, json_reply=True,
                                 timeout=CALL_TIMEOUT_S, api_key=credential)
    if refused:
        return vertex_gemini_reply(correction, model, system=pending.persona_text,
                                   max_output_tokens=MAX_ANSWER_TOKENS, json_reply=True, timeout=CALL_TIMEOUT_S,
                                   token=credential,
                                   earlier_turns=[{"role": "user", "parts": [{"text": pending.packet_text}]},
                                                  {"role": "model", "parts": [{"text": refused[0]}]}])
    return vertex_gemini_reply(pending.packet_text, model, system=pending.persona_text,
                               max_output_tokens=MAX_ANSWER_TOKENS, json_reply=True, timeout=CALL_TIMEOUT_S,
                               token=credential)


def _write_answer(path: Path, answer: dict) -> None:
    """Whole or not at all: a half-written answer would be kept forever and refused by every unblind."""
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(json.dumps(answer, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(partial, path)


def ask_judge(pending: PendingPacket, run_dir: Path, family: str, model: str, credential: str) -> Asked:
    """Ask ``model`` for ``pending``'s answer, at most :data:`ATTEMPTS` times; write the first one unblind accepts."""
    calls = tokens_in = tokens_out = unmetered = 0
    refusal: str | None = "never asked"
    refused: tuple[str, str] | None = None
    for _ in range(ATTEMPTS):
        calls += 1
        try:
            reply = _reply(family, model, pending, credential, refused)
        except ModelCallError as exc:
            refusal = f"call failed: {exc}"
            if exc.tokens_unknown:
                unmetered += 1
            else:
                tokens_in += exc.tokens_in or 0
                tokens_out += exc.tokens_out or 0
            continue
        tokens_in += reply.tokens_in
        tokens_out += reply.tokens_out
        answer = parse_json_reply(reply.text)
        refusal = answer_refusal(answer, pending.packet)
        if refusal is not None:
            refused = (reply.text, refusal)
        if refusal is None:
            _write_answer(answer_path(run_dir, pending.packet_id), {**answer, "judged_by": {"family": family,
                                                                                           "model": model}})
            break
    return Asked(pending.packet_id, calls, tokens_in, tokens_out, refusal, unmetered)


def answer_packets(run_dir: Path, family: str, model: str, pending: list[PendingPacket], *,
                   credential: str | None = None, parallel: int = 4) -> list[Asked]:
    """Ask ``family``'s ``model`` for every pending packet's answer, ``parallel`` at a time, in manifest order."""
    if family not in API_FAMILIES:
        raise JudgingError(f"the {family} family is not called through an API here; write briefs for it")
    if not pending:
        return []
    credential = credential or (openai_api_key() if family == "openai" else gcloud_access_token())
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        return list(pool.map(lambda p: ask_judge(p, Path(run_dir), family, model, credential), pending))


def write_briefs(run_dir: Path, pending: list[PendingPacket], briefs_dir: Path) -> list[Path]:
    """One self-contained brief per pending packet, ``<briefs_dir>/<packet_id>.md``, for an in-session agent."""
    briefs_dir = Path(briefs_dir)
    briefs_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for p in pending:
        path = briefs_dir / f"{p.packet_id}.md"
        persona = p.persona_path.relative_to(REPO_ROOT) if p.persona_path.is_relative_to(REPO_ROOT) else p.persona_path
        who = ("You are the restatement labeller this role describes" if p.is_labeller
               else "You are the person in this persona file")
        path.write_text(BRIEF.format(who=who, persona_path=persona, persona_text=p.persona_text.rstrip("\n"),
                                     packet_id=p.packet_id, packet_text=p.packet_text.rstrip("\n"),
                                     answer_path=answer_path(Path(run_dir).resolve(), p.packet_id)),
                        encoding="utf-8")
        written.append(path)
    return written


def render_plan(run: str, family: str, model: str, lines: list[dict], pending: list[PendingPacket],
                prices: JudgePrices, *, dry_run: bool) -> str:
    """What a run will send and its estimate: input from characters, output at the cap, so the $ is a ceiling. When
    every reply is refused, each retry resends the first ask with the refused reply and a correction after it."""
    n = len(pending)
    tokens_in = math.ceil(sum(p.characters for p in pending) / CHARS_PER_TOKEN)
    tokens_out = n * MAX_ANSWER_TOKENS
    usd = prices.usd(tokens_in, tokens_out)
    retries = ATTEMPTS - 1
    refused_usd = prices.usd(ATTEMPTS * tokens_in + retries * n * retry_added_tokens(), ATTEMPTS * tokens_out)
    return "\n".join([
        f"run {run}, family {family}, model {model}: {len(lines)} packet(s) for this family, "
        f"{len(lines) - n} answered already, {n} to ask",
        f"price in  ${prices.input.usd_per_million:.2f} per 1M tokens: {prices.input.source}",
        f"price out ${prices.output.usd_per_million:.2f} per 1M tokens: {prices.output.source}",
        f"{'dry run, nothing sent' if dry_run else 'estimate'}: {n} call(s); input ~{tokens_in:,} tokens "
        f"(characters / {CHARS_PER_TOKEN}); output at most {tokens_out:,} tokens ({MAX_ANSWER_TOKENS:,} a call) "
        f"-> at most ${usd:.4f}; up to {n * ATTEMPTS} call(s) and ${refused_usd:.4f} if every reply is refused "
        f"(each retry resends the refused reply: at most {retry_added_tokens():,} input tokens more a retry)",
    ]) + "\n"


def render_outcome(asked: list[Asked], prices: JudgePrices) -> str:
    """Each packet's outcome, then the calls, tokens and $ the run spent at ``prices``."""
    out = []
    for a in asked:
        tokens = f"{a.calls} call(s), tokens in {a.tokens_in:,} out {a.tokens_out:,}" + (
            f", {a.calls_unmetered} call(s) tokens unknown" if a.calls_unmetered else "")
        out.append(f"{a.packet_id} answered: {tokens}" if a.refusal is None
                   else f"{a.packet_id} unanswered, nothing written: {tokens}; {a.refusal[:300]}")
    tokens_in, tokens_out = sum(a.tokens_in for a in asked), sum(a.tokens_out for a in asked)
    unmetered = sum(a.calls_unmetered for a in asked)
    unanswered = [a.packet_id for a in asked if a.refusal is not None]
    out.append(f"calls {sum(a.calls for a in asked)}, tokens in {tokens_in:,} out {tokens_out:,} -> "
               f"${prices.usd(tokens_in, tokens_out):.4f} at the prices above"
               + (f", plus {unmetered} call(s) whose tokens are unknown (no usage came back; each may have been "
                  f"billed)" if unmetered else "")
               + f"; answered {len(asked) - len(unanswered)}, unanswered {len(unanswered)}"
               + (f": {', '.join(unanswered)}" if unanswered else ""))
    return "\n".join(out) + "\n"
