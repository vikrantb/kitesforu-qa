"""Runs the $0 deterministic instruments over every arm's outputs, beside the judges, as measurements.

Seven instruments: length against the word budget the workers hand the row's author, copied-template phrase count,
capitalised names the material never mentions, terms used before their meaning, dangling numbered references, the
confirmed brief's must-include asks, and wrong worked sums (in the script, and in the frozen research beside it).
None of them passes or fails anything; they say what the judges' scores do not. The four script instruments read
English only, and a row in another language reports "not measured".
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from statistics import mean

from .arithmetic_claims import wrong_sums
from .asks_delivered import asks_delivered
from .copied_phrases import CopiedPhrase, count_copied_phrases
from .dangling_references import dangling_references
from .fixtures import Arm, read_brief, read_material, read_outputs, read_research
from .length_budget import measure_length
from .rows import EvalRow
from .terms_before_meaning import terms_before_meaning
from .unsourced_names import unsourced_names


def is_english(row: EvalRow) -> bool:
    return str(row.preferences.get("language") or "en").lower().startswith("en")


def _terms(row: EvalRow, spoken: str, audience_line: str) -> dict:
    report = terms_before_meaning(spoken, audience_line)
    minutes = row.length.minutes
    return {"measured": True, "n": len(report.unexplained), "unmerged": report.unmerged_count,
            "per_minute": round(len(report.unexplained) / minutes, 2) if minutes else None,
            "terms": report.unexplained, "merged": {k: v for k, v in report.merged.items() if len(v) > 1}}


def _asks(must_include: tuple[str, ...], spoken: str, end_cta: tuple[str, ...]) -> dict:
    report = asks_delivered(list(must_include), spoken, list(end_cta))
    said, said_of = report.tally("say", "call-to-action")
    named, named_of = report.tally("subject")
    return {"measured": True, "said": said, "said_of": said_of, "named": named, "named_of": named_of,
            "left_to_judges": report.not_checkable,
            "asks": [{"ask": a.text, "kind": a.kind, "delivered": a.delivered, "how": a.how} for a in report.asks]}


def measure_outputs(rows: list[EvalRow], arms: list[Arm], fixtures: Path, phrases: list[CopiedPhrase]) -> dict:
    measured = []
    for row in rows:
        material, material_files = read_material(fixtures, row)
        brief = read_brief(fixtures, row)
        research = read_research(fixtures, row)
        english = is_english(row)
        audience_line = " ".join(filter(None, (row.who_it_is_for, brief.audience if brief else "")))
        research_sums = [w.describe() for w in wrong_sums(research)] if research and english else None
        for arm in arms:
            for output in read_outputs(arm, row.id):
                spoken = output.spoken_text()
                length = measure_length(row, spoken)
                copied = count_copied_phrases(spoken, phrases)
                names = unsourced_names(spoken, material, output.speakers)
                not_english = {"measured": False, "why": "English only"}
                measured.append({
                    "arm": arm.name, "row": row.id, "sample": output.sample,
                    "words": length.words, "target_words": length.target_words,
                    "band": [length.budget.floor, length.budget.ceiling],
                    "length_ratio": round(length.ratio, 3), "inside_band": length.inside_band,
                    "copied_phrases": {"total": sum(copied.values()), "by_phrase": dict(sorted(copied.items()))},
                    "unsourced_names": names,
                    "material_files": material_files,
                    "terms_before_meaning": _terms(row, spoken, audience_line) if english else not_english,
                    "dangling_references": dangling_references(spoken) if english else None,
                    "asks": (_asks(brief.must_include, spoken, brief.end_cta) if english and brief
                             and brief.must_include else {"measured": False,
                                                          "why": "English only" if not english
                                                          else "no confirmed brief with must-include asks"}),
                    "wrong_sums": {"script": [w.describe() for w in wrong_sums(spoken)] if english else None,
                                   "research": research_sums},
                })
    by_arm: dict[str, list[dict]] = defaultdict(list)
    for item in measured:
        by_arm[item["arm"]].append(item)
    summary = {}
    for arm, items in sorted(by_arm.items()):
        asked = [i["asks"] for i in items if i["asks"]["measured"]]
        summary[arm] = {
            "n_outputs": len(items),
            "rows": len({i["row"] for i in items}),
            "mean_length_ratio": round(mean(i["length_ratio"] for i in items), 3),
            "inside_band": f"{sum(i['inside_band'] for i in items)}/{len(items)}",
            "copied_phrases_total": sum(i["copied_phrases"]["total"] for i in items),
            "unsourced_names_total": sum(len(i["unsourced_names"]) for i in items),
            "outputs_measured_without_frozen_material": sum(1 for i in items if not i["material_files"]),
            "unexplained_terms_total": sum(i["terms_before_meaning"].get("n", 0) for i in items),
            "dangling_references_total": sum(len(i["dangling_references"] or []) for i in items),
            "asks_said": f"{sum(a['said'] for a in asked)}/{sum(a['said_of'] for a in asked)}",
            "wrong_sums_in_scripts": sum(len(i["wrong_sums"]["script"] or []) for i in items),
            "outputs_not_measured_as_english": sum(1 for i in items if not i["terms_before_meaning"]["measured"]),
        }
    return {"n_outputs": len(measured), "by_arm": summary, "outputs": measured}


def _cell_terms(item: dict) -> str:
    terms = item["terms_before_meaning"]
    if not terms["measured"]:
        return "not English"
    rate = "-" if terms["per_minute"] is None else f"{terms['per_minute']:.2f}"
    return f"{rate}/min ({terms['n']})"


def _cell_asks(item: dict, said_or_named: str) -> str:
    asks = item["asks"]
    if not asks["measured"]:
        return "no brief"
    done, of = asks[said_or_named], asks[f"{said_or_named}_of"]
    return f"{done}/{of}" if of else "none asked"


def _cell_sums(item: dict) -> str:
    sums = item["wrong_sums"]
    script = "-" if sums["script"] is None else str(len(sums["script"]))
    research = "-" if sums["research"] is None else str(len(sums["research"]))
    return f"{script} | {research}"


def render_table(report: dict) -> str:
    """One line per output: the four script instruments, then the words, in the order the outputs were measured."""
    header = (f"  {'row':<30} {'arm':<12} {'sample':<6} {'words':>6}  {'terms before meaning':<22} "
              f"{'dangling':>8}  {'asks said':>10}  {'subjects named':>14}  {'wrong sums (script | research)'}")
    lines = [header]
    for item in report["outputs"]:
        dangling = "-" if item["dangling_references"] is None else str(len(item["dangling_references"]))
        lines.append(f"  {item['row']:<30} {item['arm']:<12} {item['sample']:<6} {item['words']:>6}  "
                     f"{_cell_terms(item):<22} {dangling:>8}  {_cell_asks(item, 'said'):>10}  "
                     f"{_cell_asks(item, 'named'):>14}  {_cell_sums(item)}")
    return "\n".join(lines) + "\n"


def render_details(report: dict) -> str:
    """What each output was flagged for, so a reader can check every flag by hand."""
    out = []
    for item in report["outputs"]:
        out.append(f"{item['row']} / {item['arm']} / {item['sample']}")
        terms = item["terms_before_meaning"]
        if terms["measured"]:
            out.append(f"  terms ({terms['n']}, {terms['unmerged']} before merging): {', '.join(terms['terms'])}")
            if terms["merged"]:
                out.append(f"  merged: {terms['merged']}")
        for issue in item["dangling_references"] or []:
            out.append(f"  dangling: {issue}")
        if item["asks"]["measured"]:
            for ask in item["asks"]["asks"]:
                verdict = {True: "delivered", False: "MISSED", None: "left to the judges"}[ask["delivered"]]
                out.append(f"  ask [{ask['kind']}] {verdict}: {ask['ask']} ({ask['how']})")
        for where in ("script", "research"):
            for claim in item["wrong_sums"][where] or []:
                out.append(f"  wrong sum in the {where}: {claim}")
    return "\n".join(out) + "\n"


def render_measurements(report: dict) -> str:
    out = [f"outputs measured n={report['n_outputs']} (measurements, not gates)"]
    for arm, s in report["by_arm"].items():
        out.append(f"  {arm:<28} n={s['n_outputs']} over {s['rows']} rows | length ratio {s['mean_length_ratio']:.2f} "
                   f"(inside the workers' band: {s['inside_band']}) | copied phrases {s['copied_phrases_total']} | "
                   f"unsourced names {s['unsourced_names_total']} | terms before meaning "
                   f"{s['unexplained_terms_total']} | dangling references {s['dangling_references_total']} | "
                   f"asks said {s['asks_said']} | wrong sums in scripts {s['wrong_sums_in_scripts']}")
        if s["outputs_measured_without_frozen_material"]:
            out.append(f"    {s['outputs_measured_without_frozen_material']} output(s) had no frozen research or "
                       "plan: their names were checked against the request alone")
        if s["outputs_not_measured_as_english"]:
            out.append(f"    {s['outputs_not_measured_as_english']} output(s) are not English: the four script "
                       "instruments read English only and did not measure them")
    return "\n".join(out) + "\n"
