"""Scores judge answers per row and arm through the run's key: mean rank, keep-listening rate and the noise band.

Rank is normalised per packet: position / (outputs - 1), so 0 is best and 1 is worst whatever the packet's size.
Only typical users' (verdict) answers score; experts' answers contribute defects. The noise band of a row is the
largest spread between two samples of the same arm on it: the most a row moves when nothing but the sample changes.
A labeller's (restatement) answers are checked against :mod:`.restatement`'s definition and reported by
:mod:`.restatement_report`. Every number is reported with its n.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from .packets import DEFECTS, RESTATEMENT, VERDICT
from .restatement import TurnLabelError, read_turn_labels
from .restatement_report import Labelling, build_restatement_report, render_restatement_report


class AnswerError(ValueError):
    """Judge answers that cannot be unblinded."""


@dataclass(frozen=True)
class Judgement:
    """One verdict on one output, unblinded."""

    row: str
    arm: str
    sample: str
    family: str
    rank: float
    keep_listening: bool
    lost_points: int | None = None      # lines quoted in lost_at; None when the answer has no lost_at
    answered: int | None = None         # questions answered from this output; None when no questions were asked
    asked: int | None = None


def read_answers(answers_dir: Path) -> list[dict]:
    """Every answer under ``answers_dir`` (one JSON object per file), sorted by file name."""
    answers = []
    for path in sorted(Path(answers_dir).glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise AnswerError(f"{path.name}: not JSON ({exc})") from exc
        except (OSError, UnicodeDecodeError) as exc:
            raise AnswerError(f"{path.name}: not a readable file ({exc})") from exc
        if not isinstance(doc, dict):
            raise AnswerError(f"{path.name}: expected one JSON object")
        answers.append(doc)
    return answers


def _check_labels(packet_id: str, entries: object, labels: set[str]) -> dict[str, dict]:
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise AnswerError(f"{packet_id}: per_output must be a list of objects")
    # str(): a label a judge wrote as a list or an object is refused below as a wrong label, not a crash.
    by_label = {str(e.get("label")): e for e in entries}
    if set(by_label) != labels or len(entries) != len(labels):
        raise AnswerError(f"{packet_id}: per_output must cover each label once: "
                          f"got {sorted(by_label)}, want {sorted(labels)}")
    return by_label


def true_or_false(value: object) -> bool | None:
    """A judge's yes/no: a JSON boolean, or the word ``true`` or ``false`` that the answer shape shows
    (``packets.ANSWER_SHAPE``); None for anything else."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return {"true": True, "false": False}.get(value.strip().lower())
    return None


def _listening_record(packet_id: str, label: str, item: dict, asked: int) -> tuple[int | None, int | None]:
    """(lines where the judge got lost, questions answered) for one output; None where the answer carries neither."""
    lost = item.get("lost_at")
    if lost is not None and not isinstance(lost, list):
        raise AnswerError(f"{packet_id}: lost_at for {label} must be a list")
    if not asked:
        return (None if lost is None else len(lost)), None
    replies = item.get("answers")
    if not isinstance(replies, list) or len(replies) != asked:
        raise AnswerError(f"{packet_id}: answers for {label} must hold one entry per question ({asked})")
    answered = sum(1 for r in replies if isinstance(r, str) and r.strip())
    return (None if lost is None else len(lost)), answered


def _labellings(packet_id: str, entry: dict, per_output: dict[str, dict]) -> list[Labelling]:
    """A labeller's turn labels for each output of its packet, checked against the definition."""
    found = []
    for label, item in per_output.items():
        source = entry["labels"][label]
        try:
            labels = read_turn_labels(item.get("turns"), len(source["turn_words"]))
        except TurnLabelError as exc:
            raise AnswerError(f"{packet_id}: {label}: {exc}") from exc
        found.append(Labelling(entry["row"], source["arm"], source["sample"], entry["family"],
                               tuple(t.label for t in labels), tuple(source["turn_words"])))
    return found


def unblind_answers(key: dict, answers: list[dict]) -> tuple[list[Judgement], list[dict], set[str],
                                                             list[Labelling]]:
    """The verdict judgements, the defect reports, the answered packet ids and the labellers' turn labels. Refuses
    any malformed answer."""
    judgements: list[Judgement] = []
    defects: list[dict] = []
    answered: set[str] = set()
    labellings: list[Labelling] = []
    errors: list[str] = []
    for answer in answers:
        packet_id = str(answer.get("packet_id"))
        try:
            entry = key["packets"].get(packet_id)
            if entry is None:
                raise AnswerError(f"{packet_id}: not a packet of this run")
            if packet_id in answered:
                raise AnswerError(f"{packet_id}: answered twice")
            labels = entry["labels"]
            per_output = _check_labels(packet_id, answer.get("per_output"), set(labels))
            if entry["role"] == RESTATEMENT:
                labellings += _labellings(packet_id, entry, per_output)
            if entry["role"] == VERDICT:
                ranking = answer.get("ranking")
                if not isinstance(ranking, list) or sorted(map(str, ranking)) != sorted(labels):
                    raise AnswerError(f"{packet_id}: ranking must list every label once")
                kept = {label: true_or_false(per_output[label].get("keep_listening")) for label in labels}
                if any(k is None for k in kept.values()):
                    raise AnswerError(f"{packet_id}: keep_listening must be true or false for every label")
                questions = answer.get("questions") or []
                if not isinstance(questions, list):
                    raise AnswerError(f"{packet_id}: questions must be a list")
                last = len(ranking) - 1
                for position, label in enumerate(ranking):
                    source = labels[label]
                    lost, answered_n = _listening_record(packet_id, label, per_output[label], len(questions))
                    judgements.append(Judgement(row=entry["row"], arm=source["arm"], sample=source["sample"],
                                                family=entry["family"], rank=position / last,
                                                keep_listening=kept[label], lost_points=lost, answered=answered_n,
                                                asked=len(questions) or None))
            for label, item in per_output.items():
                found = item.get("defects") or []
                if not isinstance(found, list):
                    raise AnswerError(f"{packet_id}: defects for {label} must be a list")
                if found:
                    defects.append({"row": entry["row"], "arm": labels[label]["arm"],
                                    "sample": labels[label]["sample"], "persona": entry["persona"],
                                    "role": entry["role"], "family": entry["family"], "defects": found})
            answered.add(packet_id)
        except AnswerError as exc:
            errors.append(str(exc))
    if errors:
        raise AnswerError(f"{len(errors)} answer(s) cannot be unblinded: " + "; ".join(errors[:20]))
    return judgements, defects, answered, labellings


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _score(judgements: list[Judgement]) -> dict:
    kept = sum(j.keep_listening for j in judgements)
    score = {"mean_rank": _r(mean(j.rank for j in judgements)), "keep_listening_rate": _r(kept / len(judgements)),
             "keep_listening": f"{kept}/{len(judgements)}", "n": len(judgements)}
    lost = [j.lost_points for j in judgements if j.lost_points is not None]
    if lost:
        score["lost_points_mean"] = _r(mean(lost))
        score["lost_points_n"] = len(lost)
    asked = [j for j in judgements if j.asked]
    if asked:
        score["questions_answered"] = f"{sum(j.answered or 0 for j in asked)}/{sum(j.asked or 0 for j in asked)}"
    return score


def noise_band(judgements: list[Judgement]) -> dict:
    """Per arm, the spread between its samples' means on one row; the row's band is the largest arm spread.

    An arm with fewer than two samples has no spread; a row with no such arm has no band (None)."""
    per_arm: dict[str, dict] = {}
    by_arm: dict[str, list[Judgement]] = defaultdict(list)
    for j in judgements:
        by_arm[j.arm].append(j)
    for arm, items in sorted(by_arm.items()):
        by_sample: dict[str, list[Judgement]] = defaultdict(list)
        for j in items:
            by_sample[j.sample].append(j)
        samples = {s: _score(js) for s, js in sorted(by_sample.items())}
        if len(samples) < 2:
            per_arm[arm] = {"samples": samples, "mean_rank_spread": None, "keep_listening_spread": None}
            continue
        ranks = [mean(j.rank for j in js) for js in by_sample.values()]
        keeps = [sum(j.keep_listening for j in js) / len(js) for js in by_sample.values()]
        per_arm[arm] = {"samples": samples, "mean_rank_spread": _r(max(ranks) - min(ranks)),
                        "keep_listening_spread": _r(max(keeps) - min(keeps))}
    rank_spreads = [a["mean_rank_spread"] for a in per_arm.values() if a["mean_rank_spread"] is not None]
    keep_spreads = [a["keep_listening_spread"] for a in per_arm.values() if a["keep_listening_spread"] is not None]
    return {"mean_rank": max(rank_spreads) if rank_spreads else None,
            "keep_listening_rate": max(keep_spreads) if keep_spreads else None,
            "per_arm": per_arm}


def build_report(key: dict, answers: list[dict]) -> dict:
    judgements, defects, answered, labellings = unblind_answers(key, answers)
    unanswered = sorted(set(key["packets"]) - answered)
    roles = [key["packets"][p]["role"] for p in answered]
    rows: dict[str, dict] = {}
    for row_id in sorted({e["row"] for e in key["packets"].values() if e["role"] != RESTATEMENT}):
        row_judgements = [j for j in judgements if j.row == row_id]
        by_arm: dict[str, list[Judgement]] = defaultdict(list)
        for j in row_judgements:
            by_arm[j.arm].append(j)
        row_defects: dict[str, list[dict]] = defaultdict(list)
        for d in defects:
            if d["row"] == row_id:
                row_defects[d["arm"]].append({k: d[k] for k in ("sample", "persona", "role", "family", "defects")})
        rows[row_id] = {
            "verdict_answers": sum(1 for p in answered if key["packets"][p]["row"] == row_id
                                   and key["packets"][p]["role"] == VERDICT),
            "arms": {arm: _score(js) for arm, js in sorted(by_arm.items())},
            "noise_band": noise_band(row_judgements),
            "defects": dict(sorted(row_defects.items())),
        }
    arms: dict[str, dict] = {}
    for arm in sorted({j.arm for j in judgements}):
        mine = [j for j in judgements if j.arm == arm]
        by_family: dict[str, list[Judgement]] = defaultdict(list)
        for j in mine:
            by_family[j.family].append(j)
        arms[arm] = {**_score(mine), "by_family": {f: _score(js) for f, js in sorted(by_family.items())}}
    report = {
        "n": {"packets": len(key["packets"]), "answered": len(answered), "unanswered": len(unanswered),
              "verdict_answers": roles.count(VERDICT), "defect_answers": roles.count(DEFECTS),
              "verdict_judgements": len(judgements)},
        "unanswered_packets": unanswered,
        "rows": rows,
        "arms": arms,
    }
    if any(e["role"] == RESTATEMENT for e in key["packets"].values()):
        report["n"]["restatement_answers"] = roles.count(RESTATEMENT)
        report["restatement"] = build_restatement_report(key, labellings)
    return report


def _listening_cells(score: dict) -> str:
    cells = ""
    if "lost_points_mean" in score:
        cells += f"  lost points {score['lost_points_mean']:.2f} per read (n={score['lost_points_n']})"
    if "questions_answered" in score:
        cells += f"  questions answered {score['questions_answered']}"
    return cells


def render_report(report: dict) -> str:
    """The report as text. Every score carries its n; a missing band says why."""
    n = report["n"]
    labelled = f", restatement {n['restatement_answers']}" if "restatement_answers" in n else ""
    out = [f"packets {n['packets']} | answered {n['answered']} (verdict {n['verdict_answers']}, "
           f"defects {n['defect_answers']}{labelled}) | unanswered {n['unanswered']} | "
           f"verdict judgements {n['verdict_judgements']}"]
    if "restatement" in report and not report["rows"]:
        return "\n".join([*out, "", render_restatement_report(report["restatement"])])
    out += ["mean rank: 0 best, 1 worst, normalised per packet. Small n: read every number with its n.", ""]
    for row_id, row in report["rows"].items():
        band = row["noise_band"]
        rank_band = "none (no arm has 2 samples)" if band["mean_rank"] is None else f"{band['mean_rank']:.3f}"
        keep_band = "none" if band["keep_listening_rate"] is None else f"{band['keep_listening_rate']:.3f}"
        out.append(f"{row_id}  verdict answers n={row['verdict_answers']}  noise band: rank {rank_band}, "
                   f"keep {keep_band}")
        for arm, score in row["arms"].items():
            found = sum(len(d["defects"]) for d in row["defects"].get(arm, []))
            out.append(f"  {arm:<28} mean rank {score['mean_rank']:.3f}  keep {score['keep_listening']}  "
                       f"n={score['n']}  defects {found}{_listening_cells(score)}")
    out.append("")
    out.append("all rows, pooled over judgements:")
    for arm, score in report["arms"].items():
        families = ", ".join(f"{f} {s['mean_rank']:.3f} (n={s['n']})" for f, s in score["by_family"].items())
        out.append(f"  {arm:<28} mean rank {score['mean_rank']:.3f}  keep {score['keep_listening']}  "
                   f"n={score['n']}  by judge family: {families}")
    if "restatement" in report:
        out += ["", render_restatement_report(report["restatement"]).rstrip("\n")]
    return "\n".join(out) + "\n"
