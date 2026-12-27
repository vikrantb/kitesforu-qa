"""Reads the eval set's private fixtures directory, which never lives inside this public repo.

Layout (every path below is under the fixtures directory, default ``~/kfu-work/evals/prompt-eval-set/``)::

    rows/<row_id>/research.md          the frozen research snapshot (absent for a row with no research)
    rows/<row_id>/plan.md              the frozen plan snapshot (absent when the job had none)
    rows/<row_id>/brief.json           the confirmed brief: {"audience", "must_include", "end_cta", ...} (absent when
                                       the job had none)
    arms/<arm>/arm.json                optional: {"model": "<catalog id>", "prompt": "<what the arm's prompt is>"}
    arms/<arm>/<row_id>/<sample>.json  one output: {"dialogue": [{"speaker": ..., "text": ...}, ...]} or {"text": ...}
    hand_labels/restatement/<arm>/<row_id>/<sample>.json
                                       an output's hand label under the restatement definition (``hand_labels.py``)
    judging/<run>/                     packets/, manifest.json, key.json, answers/, report.json, report.txt

An output file may carry any other metadata (``model``, token counts); none of it reaches a judge.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .rows import EvalRow

DEFAULT_FIXTURES = Path.home() / "kfu-work" / "evals" / "prompt-eval-set"
MATERIAL_FILES = ("research.md", "plan.md")
_ARM_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class FixtureError(ValueError):
    """A fixtures directory, arm or output the harness cannot use."""


def is_inside_this_repo(path: Path) -> bool:
    """Whether ``path`` sits inside a kitesforu-qa checkout (any clone or worktree), found by its own markers."""
    resolved = Path(path).expanduser().resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / "eval_set" / "rows.yaml").is_file() and (candidate / "hero_users").is_dir():
            return True
    return False


def require_private(path: Path, what: str) -> Path:
    """``path`` expanded, refused when it is inside this public repo: fixtures and judging runs are private."""
    expanded = Path(path).expanduser()
    if is_inside_this_repo(expanded):
        raise FixtureError(f"{what} {expanded} is inside the kitesforu-qa checkout, which is PUBLIC; "
                           f"keep it in a private directory such as {DEFAULT_FIXTURES}")
    return expanded


@dataclass(frozen=True)
class Output:
    """One arm's output for one row: a script of speaker lines, or a written text."""

    arm: str
    row_id: str
    sample: str
    lines: tuple[tuple[str, str], ...] = ()
    text: str | None = None
    model: str | None = None

    def script(self) -> str:
        """What a judge reads: ``Speaker: line`` per line, or the written text as it is."""
        if self.text is not None:
            return self.text
        return "\n".join(f"{speaker}: {line}" for speaker, line in self.lines)

    def spoken_text(self) -> str:
        """The words alone, without speaker labels."""
        if self.text is not None:
            return self.text
        return "\n".join(line for _, line in self.lines)

    @property
    def speakers(self) -> frozenset[str]:
        return frozenset(speaker for speaker, _ in self.lines)


@dataclass(frozen=True)
class Arm:
    """An arm's outputs directory and the model ids it declares, which a packet must never carry."""

    name: str
    directory: Path
    models: frozenset[str] = field(default_factory=frozenset)


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureError(f"{path}: not readable JSON ({exc})") from exc


def open_arm(arms_dir: Path, name: str) -> Arm:
    if not _ARM_NAME.match(name):
        raise FixtureError(f"arm name {name!r} must be a lowercase slug")
    directory = Path(arms_dir) / name
    if not directory.is_dir():
        raise FixtureError(f"arm {name!r} has no outputs directory at {directory}")
    models: set[str] = set()
    manifest = directory / "arm.json"
    if manifest.is_file():
        doc = _read_json(manifest)
        if not isinstance(doc, dict):
            raise FixtureError(f"{manifest}: expected a JSON object")
        if isinstance(doc.get("model"), str) and doc["model"].strip():
            models.add(doc["model"].strip())
    for path in directory.glob("*/*.json"):
        doc = _read_json(path)
        if isinstance(doc, dict) and isinstance(doc.get("model"), str) and doc["model"].strip():
            models.add(doc["model"].strip())
    return Arm(name=name, directory=directory, models=frozenset(models))


def arm_names(arms_dir: Path) -> list[str]:
    """Every arm under ``arms_dir``, sorted."""
    if not Path(arms_dir).is_dir():
        raise FixtureError(f"no arms directory at {arms_dir}")
    return sorted(p.name for p in Path(arms_dir).iterdir() if p.is_dir())


def parse_output(arm: str, row_id: str, sample: str, doc: object, source: Path) -> Output:
    if not isinstance(doc, dict):
        raise FixtureError(f"{source}: expected a JSON object")
    model = doc.get("model") if isinstance(doc.get("model"), str) else None
    if "dialogue" in doc:
        dialogue = doc["dialogue"]
        if not isinstance(dialogue, list) or not dialogue:
            raise FixtureError(f"{source}: dialogue must be a non-empty list")
        lines = []
        for item in dialogue:
            if not (isinstance(item, dict) and isinstance(item.get("speaker"), str)
                    and isinstance(item.get("text"), str)):
                raise FixtureError(f"{source}: every dialogue line needs a speaker and a text")
            lines.append((item["speaker"], item["text"]))
        return Output(arm=arm, row_id=row_id, sample=sample, lines=tuple(lines), model=model)
    if isinstance(doc.get("text"), str) and doc["text"].strip():
        return Output(arm=arm, row_id=row_id, sample=sample, text=doc["text"], model=model)
    raise FixtureError(f"{source}: an output has a dialogue list or a text")


def read_outputs(arm: Arm, row_id: str) -> list[Output]:
    """Every sample ``arm`` produced for ``row_id``, sorted by sample name; empty when it produced none."""
    row_dir = arm.directory / row_id
    if not row_dir.is_dir():
        return []
    return [parse_output(arm.name, row_id, path.stem, _read_json(path), path)
            for path in sorted(row_dir.glob("*.json"))]


@dataclass(frozen=True)
class Brief:
    """The parts of a row's confirmed brief the instruments read: who it is for, what it must include, the ending."""

    audience: str = ""
    must_include: tuple[str, ...] = ()
    end_cta: tuple[str, ...] = ()


def read_brief(fixtures: Path, row: EvalRow) -> Brief | None:
    """``rows/<row_id>/brief.json``, or None when the row has no confirmed brief."""
    path = Path(fixtures) / "rows" / row.id / "brief.json"
    if not path.is_file():
        return None
    doc = _read_json(path)
    if not isinstance(doc, dict):
        raise FixtureError(f"{path}: expected a JSON object")

    def texts(key: str) -> tuple[str, ...]:
        value = doc.get(key) or []
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise FixtureError(f"{path}: {key} must be a list of text")
        return tuple(value)

    audience = doc.get("audience") or ""
    if not isinstance(audience, str):
        raise FixtureError(f"{path}: audience must be text")
    return Brief(audience=audience, must_include=texts("must_include"), end_cta=texts("end_cta"))


def read_research(fixtures: Path, row: EvalRow) -> str | None:
    """The frozen research snapshot's text, or None when the row has none."""
    path = Path(fixtures) / "rows" / row.id / "research.md"
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise FixtureError(f"{path}: not a readable text file ({exc})") from exc


def read_material(fixtures: Path, row: EvalRow) -> tuple[str, list[str]]:
    """What a writer was allowed to use for ``row``: its request and its frozen snapshots, with the files found.

    The request includes every text preference, so an interview-prep row's synthetic resume counts as material."""
    parts = [row.topic, row.who_it_is_for, *(v for v in row.preferences.values() if isinstance(v, str))]
    found = []
    for name in MATERIAL_FILES:
        path = Path(fixtures) / "rows" / row.id / name
        if path.is_file():
            try:
                parts.append(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError) as exc:
                raise FixtureError(f"{path}: not a readable text file ({exc})") from exc
            found.append(name)
    return "\n\n".join(parts), found
