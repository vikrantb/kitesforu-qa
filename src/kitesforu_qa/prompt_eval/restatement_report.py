"""Each labeller's restating share of words per arm, beside how often every two labellers agree turn by turn.

The labellers are the judge families that answered a run's restatement packets, and ``hand``: the hand label the
key carries for an output (the two synthetic controls always carry one). A labeller's shares count only when its
restated control scores above its all-new control in the same run. Agreement is per turn, over the outputs both
labellers labelled, with the controls left out because they are easy by design and would flatter the kappa: the rate
of turns given the same label and Cohen's kappa over the five labels, each with its n, pooled and per output.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

from . import restatement_controls
from .label_agreement import Agreement, label_agreement
from .packets import RESTATEMENT
from .restatement import RestatingShare, read_turn_labels, restating_share

HAND = "hand"


@dataclass(frozen=True)
class Labelling:
    """One labeller's labels for one output's turns, unblinded."""

    row: str
    arm: str
    sample: str
    labeller: str
    labels: tuple[str, ...]
    turn_words: tuple[int, ...]

    @property
    def output(self) -> str:
        return f"{self.row}/{self.arm}/{self.sample}"

    @property
    def is_control(self) -> bool:
        return restatement_controls.is_control(self.row, self.arm)

    @property
    def share(self) -> RestatingShare:
        return restating_share(self.turn_words, self.labels)


def hand_labellings(key: dict) -> list[Labelling]:
    """Every output's hand label the key carries, once per output."""
    found: dict[str, Labelling] = {}
    for entry in key["packets"].values():
        if entry["role"] != RESTATEMENT:
            continue
        for source in entry["labels"].values():
            if source.get("hand") is None:
                continue
            labels = read_turn_labels(source["hand"], len(source["turn_words"]))
            labelling = Labelling(entry["row"], source["arm"], source["sample"], HAND,
                                  tuple(t.label for t in labels), tuple(source["turn_words"]))
            found.setdefault(labelling.output, labelling)
    return list(found.values())


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _share_doc(share: RestatingShare, outputs: int) -> dict:
    return {"restating": _r(share.restating_share), "with_half": _r(share.with_half_share),
            "close": _r(share.close_share), "ask": _r(share.ask_share), "words": share.words, "outputs": outputs}


def _pooled(labellings: list[Labelling]) -> dict:
    total = RestatingShare(0, 0, 0, 0, 0)
    for labelling in labellings:
        total = total + labelling.share
    return _share_doc(total, len(labellings))


def _agreement_doc(first: str, second: str, agreement: Agreement, outputs: int) -> dict:
    return {"labellers": [first, second], "outputs": outputs, "n": agreement.n, "agreed": agreement.agreed,
            "rate": _r(agreement.rate), "kappa": _r(agreement.kappa)}


def _labeller_order(name: str) -> tuple[bool, str]:
    return name == HAND, name


def build_restatement_report(key: dict, labellings: list[Labelling]) -> dict:
    """The restatement report of one run, from the model labellings and the hand labels in its key."""
    everything = [*labellings, *hand_labellings(key)]
    labellers = sorted({lab.labeller for lab in everything}, key=_labeller_order)
    by_output: dict[str, dict[str, Labelling]] = defaultdict(dict)
    for labelling in everything:
        by_output[labelling.output][labelling.labeller] = labelling

    rows: dict[str, dict] = {}
    for row_id in sorted({lab.row for lab in everything}):
        rows[row_id] = {}
        for arm in sorted({lab.arm for lab in everything if lab.row == row_id}):
            mine = [lab for lab in everything if lab.row == row_id and lab.arm == arm]
            outputs = {lab.output: lab for lab in mine}.values()
            rows[row_id][arm] = {
                "control": mine[0].is_control, "outputs": len(outputs),
                "turns": sum(len(lab.turn_words) for lab in outputs),
                "words": sum(sum(lab.turn_words) for lab in outputs),
                "labellers": {name: _pooled([lab for lab in mine if lab.labeller == name])
                              for name in labellers if any(lab.labeller == name for lab in mine)},
            }
    arms = {arm: {name: _pooled(found) for name in labellers
                  if (found := [lab for lab in everything if lab.arm == arm and lab.labeller == name])}
            for arm in sorted({lab.arm for lab in everything})}

    controls: dict[str, dict] = {}
    for name in labellers:
        shares = {arm: by_output.get(f"{restatement_controls.ROW_ID}/{arm}/{restatement_controls.SAMPLE}", {})
                  .get(name) for arm in restatement_controls.ARMS}
        if any(s is None for s in shares.values()):
            controls[name] = {"restated": None, "all_new": None, "separates": None}
            continue
        restated = shares[restatement_controls.RESTATED_ARM].share.restating_share
        all_new = shares[restatement_controls.ALL_NEW_ARM].share.restating_share
        controls[name] = {"restated": _r(restated), "all_new": _r(all_new), "separates": restated > all_new}

    pooled, per_output = [], []
    for first, second in combinations(labellers, 2):
        both = [(found[first], found[second]) for output, found in sorted(by_output.items())
                if first in found and second in found and not found[first].is_control]
        a = [label for pair in both for label in pair[0].labels]
        b = [label for pair in both for label in pair[1].labels]
        pooled.append(_agreement_doc(first, second, label_agreement(a, b), len(both)))
        for left, right in both:
            doc = _agreement_doc(first, second, label_agreement(left.labels, right.labels), 1)
            per_output.append({"output": left.output, **doc})

    packets = [p for p in key["packets"].values() if p["role"] == RESTATEMENT]
    return {
        "definition_sha256": key.get("restatement_definition_sha256"),
        "packets": len(packets),
        "labelled": len(labellings),
        "labellers": labellers,
        "rows": rows,
        "arms": arms,
        "controls": controls,
        "agreement": {"pooled": pooled, "per_output": per_output},
    }


def _pct(value: float | None) -> str:
    return "  n/a" if value is None else f"{value * 100:5.1f}%"


def _share_cells(share: dict) -> str:
    return (f"restates {_pct(share['restating'])}  with half {_pct(share['with_half'])}  "
            f"close {_pct(share['close'])}  asks {_pct(share['ask'])}  ({share['words']:,} words, "
            f"{share['outputs']} output(s))")


def _kappa(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.2f}"


def render_restatement_report(report: dict) -> str:
    """The restatement report as text; every share and agreement carries its n."""
    sha = report["definition_sha256"]
    out = [f"restatement: {report['labelled']} of {report['packets']} labeller packet(s) answered; labellers "
           f"{', '.join(report['labellers']) or 'none'}; definition sha256 {sha[:12] if sha else 'not recorded'}",
           "share of words: restates, then with half-new turns added; the close and the asks are reported apart.",
           ""]
    for row_id, arms in report["rows"].items():
        for arm, item in arms.items():
            tag = "  (synthetic control)" if item["control"] else ""
            out.append(f"{row_id}  {arm}: {item['outputs']} output(s), {item['turns']} turns, "
                       f"{item['words']:,} words{tag}")
            out += [f"  {name:<10} {_share_cells(share)}" for name, share in item["labellers"].items()]
    out.append("")
    out.append("controls: a labeller's shares count only when its restated control scores above its all-new one")
    for name, control in report["controls"].items():
        if control["separates"] is None:
            out.append(f"  {name:<10} not measured: it did not label both controls")
        else:
            verdict = "separates" if control["separates"] else "DOES NOT SEPARATE: its shares do not count"
            out.append(f"  {name:<10} restated {_pct(control['restated'])}, all-new {_pct(control['all_new'])}: "
                       f"{verdict}")
    out.append("")
    out.append("agreement per turn, pooled over the outputs both labelled (controls left out):")
    for item in report["agreement"]["pooled"]:
        first, second = item["labellers"]
        if item["n"] == 0:
            out.append(f"  {first} ~ {second}: no output labelled by both")
            continue
        out.append(f"  {first} ~ {second}: n={item['n']} turns over {item['outputs']} output(s), agreed "
                   f"{item['agreed']} ({item['rate']:.2f}), kappa {_kappa(item['kappa'])}")
    if report["agreement"]["per_output"]:
        out.append("per output:")
        for item in report["agreement"]["per_output"]:
            first, second = item["labellers"]
            out.append(f"  {item['output']}  {first} ~ {second}: n={item['n']}, agreed {item['agreed']} "
                       f"({item['rate']:.2f}), kappa {_kappa(item['kappa'])}")
    return "\n".join(out) + "\n"
