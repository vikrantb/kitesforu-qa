"""Reads the hand label of an output's turns from the private fixtures directory, refused when it has drifted.

A hand label is ``hand_labels/restatement/<arm>/<row_id>/<sample>.json`` under the fixtures directory, labelled under
:mod:`.restatement`'s definition::

    {"labelled_by": "...", "source": "...",
     "turns": [{"turn": 1, "starts": "the turn's first words", "label": "new", "earlier": [], "why": "..."}, ...]}

Each turn's ``starts`` must open that turn's text, so a label written for another version of the script is refused
rather than scored against the wrong turns. Hand labels hold real script text: they never enter this public repo.
"""
from __future__ import annotations

import json
from pathlib import Path

from .fixtures import FixtureError, Output
from .restatement import Turn, TurnLabel, TurnLabelError, read_turn_labels

HAND_LABELS_DIR = Path("hand_labels") / "restatement"


def _normalised(text: str) -> str:
    return " ".join(text.split())


def read_hand_label(hand_dir: Path, output: Output, turns: list[Turn]) -> tuple[TurnLabel, ...] | None:
    """``output``'s hand label, checked against its ``turns``; None when the fixtures hold none for it."""
    path = Path(hand_dir) / output.arm / output.row_id / f"{output.sample}.json"
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureError(f"{path}: not readable JSON ({exc})") from exc
    raw = doc.get("turns") if isinstance(doc, dict) else None
    try:
        labels = read_turn_labels(raw, len(turns))
    except TurnLabelError as exc:
        raise FixtureError(f"{path}: {exc}") from exc
    drifted = []
    for item in raw:
        starts = _normalised(str(item.get("starts") or ""))
        turn = turns[int(item["turn"]) - 1]
        if not starts or not _normalised(turn.text).startswith(starts):
            drifted.append(f"turn {turn.number} starts {_normalised(turn.text)[:40]!r}, not {starts[:40]!r}")
    if drifted:
        raise FixtureError(f"{path}: the hand label is for other turns than this output's: " + "; ".join(drifted[:5]))
    return labels
