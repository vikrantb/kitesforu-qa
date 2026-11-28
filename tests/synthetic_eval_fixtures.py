"""Writes a synthetic private-fixtures directory for the prompt-eval tests: arms, their outputs, a row's material."""

import json
from pathlib import Path


def write_output(fixtures: Path, arm_name: str, row_id: str, sample: str, lines: list[tuple[str, str]],
                 **meta) -> Path:
    path = fixtures / "arms" / arm_name / row_id / f"{sample}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"dialogue": [{"speaker": s, "text": t} for s, t in lines], **meta}))
    return path


def write_arm_manifest(fixtures: Path, arm_name: str, **fields) -> Path:
    path = fixtures / "arms" / arm_name / "arm.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fields))
    return path


def write_material(fixtures: Path, row_id: str, research: str = "", plan: str = "") -> None:
    row_dir = fixtures / "rows" / row_id
    row_dir.mkdir(parents=True, exist_ok=True)
    if research:
        (row_dir / "research.md").write_text(research)
    if plan:
        (row_dir / "plan.md").write_text(plan)
