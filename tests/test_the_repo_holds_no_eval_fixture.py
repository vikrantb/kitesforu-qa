"""No committed file in this public repo is a frozen eval-set fixture: research, a plan, a script or a judging run.

The eval set's fixtures hold real research and real scripts and live in a private directory
(~/kfu-work/evals/prompt-eval-set/). This test refuses the shapes a fixture takes when it is copied in by mistake:
- anything under eval_set/ but the three files that belong there;
- a path with a directory or file named after an eval row (the fixtures layout is keyed by row id);
- a file named like a snapshot (research.*, plan.*, script.*, brief.*);
- a judging run (judging/..., packets/pNNNN.json);
- outside tests/, a file holding three or more dialogue lines in the {"speaker": ..., "text": ...} shape.
Tests may hold synthetic dialogue; that is the one place a script shape is allowed.
"""

import re
from pathlib import Path

import pytest
import yaml
from committed_files import committed_files

REPO_ROOT = Path(__file__).resolve().parents[1]
EVAL_SET_FILES = {"eval_set/rows.yaml", "eval_set/copied_phrases.yaml", "eval_set/README.md"}
SNAPSHOT_STEMS = {"research", "plan", "script", "research_snapshot", "plan_snapshot", "brief"}
JUDGING_RUN = re.compile(r"(^|/)judging/|(^|/)packets/p\d{4}\.json$")
DIALOGUE_LINE = re.compile(r'"speaker"\s*:\s*"[^"\n]*"\s*,\s*"text"\s*:')
DIALOGUE_LINES_ALLOWED = 2


def row_ids(root: Path) -> set[str]:
    doc = yaml.safe_load((root / "eval_set" / "rows.yaml").read_text(encoding="utf-8"))
    return {row["id"] for row in doc["rows"]}


def fixture_shaped(root: Path, files: list[str], ids: set[str]) -> list[str]:
    """Each committed file that looks like an eval fixture, with the reason."""
    found = []
    for name in files:
        path = Path(name)
        parts = set(path.parts[:-1]) | {path.stem, path.name}
        if name.startswith("eval_set/") and name not in EVAL_SET_FILES:
            found.append(f"{name}: eval_set/ holds only {sorted(EVAL_SET_FILES)}")
        if parts & ids:
            found.append(f"{name}: named after eval row {sorted(parts & ids)}")
        if path.stem.lower() in SNAPSHOT_STEMS:
            found.append(f"{name}: named like a frozen snapshot")
        if JUDGING_RUN.search(name):
            found.append(f"{name}: a judging run")
        if not name.startswith("tests/") and (root / name).is_file():
            text = (root / name).read_text(encoding="utf-8", errors="ignore")
            if len(DIALOGUE_LINE.findall(text)) > DIALOGUE_LINES_ALLOWED:
                found.append(f"{name}: holds a script (dialogue lines)")
    return found


def test_no_committed_file_is_an_eval_fixture():
    files = committed_files(REPO_ROOT)
    # Positive controls: the scan reached the eval set itself, and the dialogue probe finds the synthetic scripts
    # the tests are allowed to hold (a probe that finds nothing anywhere has not looked).
    assert EVAL_SET_FILES <= set(files), "the scan missed the eval set's own files"
    test_scripts = [n for n in files if n.startswith("tests/") and n.endswith(".py")
                    and len(DIALOGUE_LINE.findall((REPO_ROOT / n).read_text(encoding="utf-8"))) > 0]
    assert test_scripts, "the dialogue probe found no dialogue anywhere, so it cannot be trusted to find a fixture"
    assert fixture_shaped(REPO_ROOT, files, row_ids(REPO_ROOT)) == []


SCRIPT_JSON = '{"dialogue": [' + ", ".join(
    f'{{"speaker": "Host{i % 2 + 1}", "text": "line {i}"}}' for i in range(3)) + "]}"

PLANTED = {
    "a stray file in eval_set": ("eval_set/frozen/notes.md", "anything"),
    "a row-keyed directory": ("data/short-ai-next-word/notes.md", "anything"),
    "a row-keyed file": ("reports/long-debate.txt", "anything"),
    "a research snapshot": ("docs/research.md", "anything"),
    "a plan snapshot": ("docs/plan.json", "{}"),
    "a confirmed brief": ("docs/brief.json", "{}"),
    "a judging run": ("reports/judging/run1/key.txt", "anything"),
    "a packet": ("reports/packets/p0001.json", "{}"),
    "a script outside tests": ("reports/sample.txt", SCRIPT_JSON),
}


@pytest.mark.parametrize("what", sorted(PLANTED))
def test_each_fixture_shape_is_caught(tmp_path, what):
    (tmp_path / "eval_set").mkdir()
    (tmp_path / "eval_set" / "rows.yaml").write_text((REPO_ROOT / "eval_set" / "rows.yaml").read_text())
    name, content = PLANTED[what]
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text(content)
    files = committed_files(tmp_path)
    found = fixture_shaped(tmp_path, files, row_ids(tmp_path))
    assert [f for f in found if f.startswith(name)], f"{what} was not caught: {found}"
    assert not [f for f in found if f.startswith("eval_set/rows.yaml")], "the rows file itself was flagged"


def test_a_synthetic_script_in_tests_is_allowed(tmp_path):
    (tmp_path / "eval_set").mkdir()
    (tmp_path / "eval_set" / "rows.yaml").write_text((REPO_ROOT / "eval_set" / "rows.yaml").read_text())
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(f"SCRIPT = '{SCRIPT_JSON}'")
    assert fixture_shaped(tmp_path, committed_files(tmp_path), row_ids(tmp_path)) == []
