"""Runs the $0 deterministic instruments over every arm's outputs, beside the judges, as measurements.

Three instruments: length against the word budget the workers hand the row's author, copied-template phrase count, and capitalised names the
material never mentions. None of them passes or fails anything; they say what the judges' scores do not.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from statistics import mean

from .copied_phrases import CopiedPhrase, count_copied_phrases
from .fixtures import Arm, read_material, read_outputs
from .length_budget import measure_length
from .rows import EvalRow
from .unsourced_names import unsourced_names


def measure_outputs(rows: list[EvalRow], arms: list[Arm], fixtures: Path, phrases: list[CopiedPhrase]) -> dict:
    measured = []
    for row in rows:
        material, material_files = read_material(fixtures, row)
        for arm in arms:
            for output in read_outputs(arm, row.id):
                spoken = output.spoken_text()
                length = measure_length(row, spoken)
                copied = count_copied_phrases(spoken, phrases)
                names = unsourced_names(spoken, material, output.speakers)
                measured.append({
                    "arm": arm.name, "row": row.id, "sample": output.sample,
                    "words": length.words, "target_words": length.target_words,
                    "band": [length.budget.floor, length.budget.ceiling],
                    "length_ratio": round(length.ratio, 3), "inside_band": length.inside_band,
                    "copied_phrases": {"total": sum(copied.values()), "by_phrase": dict(sorted(copied.items()))},
                    "unsourced_names": names,
                    "material_files": material_files,
                })
    by_arm: dict[str, list[dict]] = defaultdict(list)
    for item in measured:
        by_arm[item["arm"]].append(item)
    summary = {
        arm: {
            "n_outputs": len(items),
            "rows": len({i["row"] for i in items}),
            "mean_length_ratio": round(mean(i["length_ratio"] for i in items), 3),
            "inside_band": f"{sum(i['inside_band'] for i in items)}/{len(items)}",
            "copied_phrases_total": sum(i["copied_phrases"]["total"] for i in items),
            "unsourced_names_total": sum(len(i["unsourced_names"]) for i in items),
            "outputs_measured_without_frozen_material": sum(1 for i in items if not i["material_files"]),
        }
        for arm, items in sorted(by_arm.items())
    }
    return {"n_outputs": len(measured), "by_arm": summary, "outputs": measured}


def render_measurements(report: dict) -> str:
    out = [f"outputs measured n={report['n_outputs']} (measurements, not gates)"]
    for arm, s in report["by_arm"].items():
        out.append(f"  {arm:<28} n={s['n_outputs']} over {s['rows']} rows | length ratio {s['mean_length_ratio']:.2f} "
                   f"(inside the workers' band: {s['inside_band']}) | copied phrases {s['copied_phrases_total']} | "
                   f"unsourced names {s['unsourced_names_total']}")
        if s["outputs_measured_without_frozen_material"]:
            out.append(f"    {s['outputs_measured_without_frozen_material']} output(s) had no frozen research or "
                       "plan: their names were checked against the request alone")
    return "\n".join(out) + "\n"
