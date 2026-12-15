"""Builds blind judge packets: each judge pass gets the request and every arm's outputs, shuffled and anonymised.

A packet carries the row's request (what was asked, for whom) and the outputs under neutral labels ("Script A").
It never carries an arm name, a model id, a prompt or a sample number: those go only in the key, written to its
own file. Every (row, persona, family) is judged twice, in two orders: the second is the first reversed, so every
output's two positions add up to the same total and no arm gains from being read first or last.

A restatement pass is a labeller, not a persona: it reads one output, split into numbered turns, and labels every
turn under :mod:`.restatement`'s definition, once per output and family. Every run with restatement passes also
labels the two synthetic controls (:mod:`.restatement_controls`), and its key carries each output's turn word counts
and its hand label where the fixtures hold one; a packet never carries a hand label.
"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path

from . import restatement_controls
from .fixtures import Arm, FixtureError, Output, read_outputs
from .hand_labels import read_hand_label
from .restatement import DEFINITION, LABELLER, TurnLabel, numbered_turns
from .rows import EvalRow

FAMILIES = ("anthropic", "openai", "google")
VERDICT = "verdict"   # a typical user: keep going, sounds like a person, did it do what I came for, ranking
DEFECTS = "defects"   # an expert: defects only, worst first
RESTATEMENT = "restatement"   # a labeller: which turns restate an earlier point, under one written definition
ROLES = (VERDICT, DEFECTS, RESTATEMENT)
DEFAULT_ROLES = (VERDICT, DEFECTS)
#: The roles that rank or compare a row's outputs side by side, and so need every arm's output on every row.
COMPARING_ROLES = frozenset({VERDICT, DEFECTS})

INSTRUCTIONS = {
    VERDICT: (
        "You are {persona}, an ordinary person: read your persona file in hero_users/personas/ and judge as "
        "yourself. Below is what someone asked for and {n} versions of it, in no particular order. You are not "
        "told who or what made them; do not guess. Read each version once, the way you would actually meet it. "
        "For each version answer: would you keep going to the end (if not, quote the line where you would stop); "
        "how much it sounds like a real person (1-5); did it do what was asked (yes or no, and why); every line "
        "where you got lost, quoted, with why (none is an empty list); its defects, worst first. If your persona "
        "file asks you to write questions before reading, write them once in questions, from the request alone, "
        "and answer them for each version in answers, null where that version never told you. Then rank every "
        "version from best to worst. Reply with JSON in answer_shape."
    ),
    DEFECTS: (
        "You are {persona}, an expert reviewer: read your persona file in hero_users/personas/ and judge in your "
        "own domain. Below is what someone asked for and {n} versions of it, in no particular order. You are not "
        "told who or what made them; do not guess. For each version list its defects, worst first, quoting the "
        "line each one is in. Defects only: no ranking, no verdict. Reply with JSON in answer_shape."
    ),
    RESTATEMENT: (
        "Below is what someone asked for and one script made for it, split into numbered turns. You are not told "
        "who or what made it; do not guess. First write the piece's thesis, its main point, in one sentence. Then "
        "label every turn, in order, under the written definition below: restates, half, close, ask or new. For a "
        "turn you label restates or half, list in earlier the numbers of the earlier turns whose point it repeats. "
        "Give every label a one-line reason in why. Reply with JSON in answer_shape.\n\nThe definition:\n\n"
        + DEFINITION
    ),
}

ANSWER_SHAPE = {
    VERDICT: {
        "packet_id": "<this packet's id>",
        "questions": ["only when your persona file asks for them: written from the request before reading"],
        "per_output": [{
            "label": "Script A",
            "keep_listening": "true or false",
            "stop_at": "the line where you would stop, or null",
            "sounds_like_a_person": "1-5",
            "did_what_was_asked": "true or false",
            "why": "one or two sentences",
            "lost_at": ["each line where you got lost, quoted, and why; an empty list when you never were"],
            "answers": ["one per question, in order: your answer from this version, or null"],
            "defects": ["worst first"],
        }],
        "ranking": ["every label, best first"],
    },
    DEFECTS: {
        "packet_id": "<this packet's id>",
        "per_output": [{"label": "Script A", "defects": ["worst first, quoting the line"]}],
    },
    RESTATEMENT: {
        "packet_id": "<this packet's id>",
        "per_output": [{
            "label": "Script A",
            "thesis": "the piece's main point, in one sentence",
            "turns": [
                {"turn": 1, "label": "new", "earlier": [], "why": "one line: why this label"},
                {"turn": 2, "label": "new, restates, half, close or ask", "earlier": [1],
                 "why": "one line; earlier lists the turns it repeats, and is [] unless restates or half"},
            ],
        }],
    },
}


class BlindingError(ValueError):
    """A packet would have told the judge something about who or what made an output."""


def output_labels(n: int) -> list[str]:
    """``Script A`` .. ``Script Z``, then ``Script AA``, ``Script AB`` ...; n labels, in order."""
    labels = []
    for i in range(n):
        name, k = "", i
        while True:
            name = chr(ord("A") + k % 26) + name
            k = k // 26 - 1
            if k < 0:
                break
        labels.append(f"Script {name}")
    return labels


@dataclass(frozen=True)
class JudgePass:
    """One judge reading one row's outputs in one order."""

    row: EvalRow
    persona: str
    role: str
    family: str
    order: int
    outputs: tuple[Output, ...]


def two_orders(outputs: list[Output], seed: int, row_id: str, persona: str, family: str) -> tuple[list[Output], ...]:
    """A seeded shuffle of ``outputs`` for this judge, and that shuffle reversed."""
    first = list(outputs)
    random.Random(f"{seed}:{row_id}:{persona}:{family}").shuffle(first)
    return first, list(reversed(first))


def collect_outputs(rows: list[EvalRow], arms: list[Arm], *, compared: bool = True) -> dict[str, list[Output]]:
    """Every arm's outputs per row. When the outputs are ``compared``, refused when an arm produced nothing for a row:
    every row compares every arm. Labelled one by one, refused only when an arm produced nothing on any row."""
    gaps = []
    by_row: dict[str, list[Output]] = {}
    for row in rows:
        outputs: list[Output] = []
        for arm in arms:
            found = read_outputs(arm, row.id)
            if not found and compared:
                gaps.append(f"{arm.name}/{row.id}")
            outputs.extend(found)
        if len(outputs) < 2 and compared:
            gaps.append(f"{row.id} has {len(outputs)} output(s); a ranking needs at least 2")
        by_row[row.id] = outputs
    if not compared:
        gaps += [f"{arm.name} on any of {[r.id for r in rows]}" for arm in arms
                 if not any(o.arm == arm.name for outputs in by_row.values() for o in outputs)]
    if gaps:
        raise FixtureError("outputs missing (choose rows with --row, or arms with --arm): " + ", ".join(gaps))
    return by_row


def plan_passes(rows: list[EvalRow], outputs_by_row: dict[str, list[Output]], families: tuple[str, ...],
                roles: tuple[str, ...], seed: int) -> list[JudgePass]:
    passes = []
    for row in rows:
        judges = [(VERDICT, p) for p in row.typical_judges] + [(DEFECTS, p) for p in row.expert_judges]
        for role, persona in judges:
            if role not in roles:
                continue
            for family in families:
                for order, ordered in enumerate(two_orders(outputs_by_row[row.id], seed, row.id, persona, family)):
                    passes.append(JudgePass(row, persona, role, family, order, tuple(ordered)))
        if RESTATEMENT in roles:
            passes += [JudgePass(row, LABELLER, RESTATEMENT, family, 0, (output,))
                       for output in outputs_by_row[row.id] for family in families]
    return passes


def _labelled_output(label: str, output: Output) -> dict:
    """One output as a labeller reads it: its numbered turns, each with its speaker when it has one."""
    turns = [{"turn": t.number, **({"speaker": t.speaker} if t.speaker else {}), "text": t.text}
             for t in numbered_turns(output)]
    return {"label": label, "turns": turns}


def packet_doc(packet_id: str, judge_pass: JudgePass) -> dict:
    """Everything the judge sees, and nothing else."""
    row = judge_pass.row
    labels = output_labels(len(judge_pass.outputs))
    labelling = judge_pass.role == RESTATEMENT
    return {
        "packet_id": packet_id,
        "judge": {"persona": judge_pass.persona, "role": judge_pass.role},
        "request": {
            "what": f"{row.format}, {row.length.describe()}",
            "who_it_is_for": row.who_it_is_for,
            "ask": row.topic,
        },
        "instructions": (INSTRUCTIONS[RESTATEMENT] if labelling else
                         INSTRUCTIONS[judge_pass.role].format(persona=judge_pass.persona, n=len(labels))),
        "answer_shape": ANSWER_SHAPE[judge_pass.role],
        "outputs": [_labelled_output(label, output) if labelling else {"label": label, "script": output.script()}
                    for label, output in zip(labels, judge_pass.outputs, strict=True)],
    }


def _hand_label_doc(labels: tuple[TurnLabel, ...] | None) -> list[dict] | None:
    return None if labels is None else [{"turn": t.turn, "label": t.label, "earlier": list(t.earlier), "why": t.why}
                                        for t in labels]


def _key_label(output: Output, role: str, hand_labels_dir: Path | None) -> dict:
    """What the key holds about one output: its arm and sample; for a labeller, also its turns' words and its hand
    label (the controls' own, else the fixtures' when they hold one)."""
    entry: dict = {"arm": output.arm, "sample": output.sample}
    if role == RESTATEMENT:
        turns = numbered_turns(output)
        if restatement_controls.is_control(output.row_id, output.arm):
            hand = restatement_controls.hand_labels(output.arm)
        else:
            hand = read_hand_label(hand_labels_dir, output, turns) if hand_labels_dir else None
        entry.update(turn_words=[t.words for t in turns], hand=_hand_label_doc(hand))
    return entry


@dataclass(frozen=True)
class JudgingRun:
    packets: dict[str, dict]
    manifest: list[dict]
    key: dict


def build_run(rows: list[EvalRow], arms: list[Arm], *, families: tuple[str, ...] = FAMILIES,
              roles: tuple[str, ...] = DEFAULT_ROLES, seed: int = 0,
              hand_labels_dir: Path | None = None) -> JudgingRun:
    """The packets, the dispatch manifest and the key for one judging run, built in memory and leak-checked.

    With restatement passes, the two synthetic controls are labelled too, on a row of their own."""
    unknown = sorted(set(families) - set(FAMILIES)) + sorted(set(roles) - set(ROLES))
    if unknown:
        raise ValueError(f"unknown families or roles: {unknown}")
    outputs_by_row = collect_outputs(rows, arms, compared=bool(COMPARING_ROLES & set(roles)))
    if RESTATEMENT in roles:
        taken = sorted({a.name for a in arms} & set(restatement_controls.ARMS))
        if taken or restatement_controls.ROW_ID in outputs_by_row:
            raise FixtureError(f"arm or row names {taken or [restatement_controls.ROW_ID]} are the restatement "
                               f"controls' own; rename them")
        rows = [*rows, restatement_controls.ROW]
        outputs_by_row[restatement_controls.ROW_ID] = restatement_controls.control_outputs()
    passes = plan_passes(rows, outputs_by_row, families, roles, seed)
    packets: dict[str, dict] = {}
    manifest: list[dict] = []
    key_packets: dict[str, dict] = {}
    for index, judge_pass in enumerate(passes, start=1):
        packet_id = f"p{index:04d}"
        packets[packet_id] = packet_doc(packet_id, judge_pass)
        manifest.append({"packet_id": packet_id, "file": f"packets/{packet_id}.json", "row": judge_pass.row.id,
                         "persona": judge_pass.persona, "role": judge_pass.role, "family": judge_pass.family})
        if judge_pass.role == RESTATEMENT:
            pair = None
        else:
            pair = f"p{index + 1:04d}" if judge_pass.order == 0 else f"p{index - 1:04d}"
        labels = output_labels(len(judge_pass.outputs))
        key_packets[packet_id] = {
            "row": judge_pass.row.id, "persona": judge_pass.persona, "role": judge_pass.role,
            "family": judge_pass.family, "order": judge_pass.order, "pair": pair,
            "labels": {label: _key_label(o, judge_pass.role, hand_labels_dir)
                       for label, o in zip(labels, judge_pass.outputs, strict=True)},
        }
    refuse_leaks(packets, arms)
    key = {"version": 1, "seed": seed, "families": list(families), "roles": list(roles),
           "arms": {arm.name: {"models": sorted(arm.models)} for arm in arms},
           "packets": key_packets}
    if RESTATEMENT in roles:
        key["restatement_definition_sha256"] = hashlib.sha256(DEFINITION.encode("utf-8")).hexdigest()
    return JudgingRun(packets=packets, manifest=manifest, key=key)


def refuse_leaks(packets: dict[str, dict], arms: list[Arm]) -> None:
    """Refuse the run when any packet's text names a model an arm declared, e.g. a writer that signed its output.

    Arm names and prompts never enter a packet by construction (:func:`packet_doc` copies the script alone)."""
    models = sorted({m for arm in arms for m in arm.models})
    leaks = []
    for packet_id, doc in packets.items():
        text = json.dumps(doc, ensure_ascii=False).lower()
        leaks += [f"{packet_id} names {m!r}" for m in models if m.lower() in text]
    if leaks:
        raise BlindingError("a packet would unblind its judge: " + "; ".join(leaks[:20]))


def write_run(run: JudgingRun, run_dir: Path) -> None:
    """Write ``packets/<id>.json`` and ``manifest.json`` for the judges, and ``key.json`` apart from them.

    Refused when ``run_dir`` exists: a key overwritten under existing answers would unblind them wrongly."""
    run_dir = Path(run_dir)
    if run_dir.exists():
        raise FixtureError(f"judging run {run_dir} already exists; name a new run")
    (run_dir / "packets").mkdir(parents=True)
    (run_dir / "answers").mkdir()
    for packet_id, doc in run.packets.items():
        (run_dir / "packets" / f"{packet_id}.json").write_text(
            json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    (run_dir / "manifest.json").write_text(json.dumps(run.manifest, indent=1), encoding="utf-8")
    (run_dir / "key.json").write_text(json.dumps(run.key, ensure_ascii=False, indent=1), encoding="utf-8")
