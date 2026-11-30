"""Scores judge answers per row and arm through the run's key: mean rank, keep-listening rate and the noise band.

Rank is normalised per packet: position / (outputs - 1), so 0 is best and 1 is worst whatever the packet's size.
Only typical users' (verdict) answers score; experts' answers contribute defects. The noise band of a row is the
largest spread between two samples of the same arm on it: the most a row moves when nothing but the sample changes.
Every number is reported with its n.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from .packets import DEFECTS, VERDICT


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
    by_label = {e.get("label"): e for e in entries}
    if set(by_label) != labels or len(entries) != len(labels):
        raise AnswerError(f"{packet_id}: per_output must cover each label once: "
                          f"got {sorted(map(str, by_label))}, want {sorted(labels)}")
    return by_label


def true_or_false(value: object) -> bool | None:
    """A judge's yes/no: a JSON boolean, or the word ``true`` or ``false`` that the answer shape shows
    (``packets.ANSWER_SHAPE``); None for anything else."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return {"true": True, "false": False}.get(value.strip().lower())
    return None


def unblind_answers(key: dict, answers: list[dict]) -> tuple[list[Judgement], list[dict], set[str]]:
    """The verdict judgements, the defect reports, and the answered packet ids. Refuses any malformed answer."""
    judgements: list[Judgement] = []
    defects: list[dict] = []
    answered: set[str] = set()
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
            if entry["role"] == VERDICT:
                ranking = answer.get("ranking")
                if not isinstance(ranking, list) or sorted(map(str, ranking)) != sorted(labels):
                    raise AnswerError(f"{packet_id}: ranking must list every label once")
                kept = {label: true_or_false(per_output[label].get("keep_listening")) for label in labels}
                if any(k is None for k in kept.values()):
                    raise AnswerError(f"{packet_id}: keep_listening must be true or false for every label")
                last = len(ranking) - 1
                for position, label in enumerate(ranking):
                    source = labels[label]
                    judgements.append(Judgement(row=entry["row"], arm=source["arm"], sample=source["sample"],
                                                family=entry["family"], rank=position / last,
                                                keep_listening=kept[label]))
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
    return judgements, defects, answered


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _score(judgements: list[Judgement]) -> dict:
    kept = sum(j.keep_listening for j in judgements)
    return {"mean_rank": _r(mean(j.rank for j in judgements)), "keep_listening_rate": _r(kept / len(judgements)),
            "keep_listening": f"{kept}/{len(judgements)}", "n": len(judgements)}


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
    judgements, defects, answered = unblind_answers(key, answers)
    unanswered = sorted(set(key["packets"]) - answered)
    roles = [key["packets"][p]["role"] for p in answered]
    rows: dict[str, dict] = {}
    for row_id in sorted({e["row"] for e in key["packets"].values()}):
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
    return {
        "n": {"packets": len(key["packets"]), "answered": len(answered), "unanswered": len(unanswered),
              "verdict_answers": roles.count(VERDICT), "defect_answers": roles.count(DEFECTS),
              "verdict_judgements": len(judgements)},
        "unanswered_packets": unanswered,
        "rows": rows,
        "arms": arms,
    }


def render_report(report: dict) -> str:
    """The report as text. Every score carries its n; a missing band says why."""
    n = report["n"]
    out = [f"packets {n['packets']} | answered {n['answered']} (verdict {n['verdict_answers']}, "
           f"defects {n['defect_answers']}) | unanswered {n['unanswered']} | "
           f"verdict judgements {n['verdict_judgements']}",
           "mean rank: 0 best, 1 worst, normalised per packet. Small n: read every number with its n.", ""]
    for row_id, row in report["rows"].items():
        band = row["noise_band"]
        rank_band = "none (no arm has 2 samples)" if band["mean_rank"] is None else f"{band['mean_rank']:.3f}"
        keep_band = "none" if band["keep_listening_rate"] is None else f"{band['keep_listening_rate']:.3f}"
        out.append(f"{row_id}  verdict answers n={row['verdict_answers']}  noise band: rank {rank_band}, "
                   f"keep {keep_band}")
        for arm, score in row["arms"].items():
            found = sum(len(d["defects"]) for d in row["defects"].get(arm, []))
            out.append(f"  {arm:<28} mean rank {score['mean_rank']:.3f}  keep {score['keep_listening']}  "
                       f"n={score['n']}  defects {found}")
    out.append("")
    out.append("all rows, pooled over judgements:")
    for arm, score in report["arms"].items():
        families = ", ".join(f"{f} {s['mean_rank']:.3f} (n={s['n']})" for f, s in score["by_family"].items())
        out.append(f"  {arm:<28} mean rank {score['mean_rank']:.3f}  keep {score['keep_listening']}  "
                   f"n={score['n']}  by judge family: {families}")
    return "\n".join(out) + "\n"
