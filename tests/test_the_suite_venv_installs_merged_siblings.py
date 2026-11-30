"""The suite venv installs each sibling library (schemas, audiocore, covercore, motioncore) as merged on origin.

``scripts/run-suite.sh --provision`` copies the workers venv's package list, where those siblings are editable installs
of the shared checkouts. A shared checkout can sit on a feature branch with uncommitted edits (audiocore did), so the
suite tested whatever that tree held. ``scripts/sibling_sources.py`` swaps each for an archive of its fetched default
branch. Throwaway repos with bare origins; no network.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sibling_sources.py"
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          env=GIT_ENV).stdout.strip()


def commit(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"{name}: {text}")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def sibling(tmp_path: Path):
    """A sibling checkout on a feature branch with an uncommitted edit, and a second clone that can push to origin."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    checkout = tmp_path / "kitesforu-lib"
    subprocess.run(["git", "clone", "-q", str(origin), str(checkout)], check=True, capture_output=True)
    git(checkout, "checkout", "-q", "-b", "main")
    merged = commit(checkout, "version.txt", "merged")
    git(checkout, "push", "-q", "origin", "main")
    git(checkout, "checkout", "-q", "-b", "feat/unmerged")
    commit(checkout, "version.txt", "feature branch")
    (checkout / "version.txt").write_text("uncommitted edit")
    return {"origin": origin, "checkout": checkout, "merged": merged, "tmp": tmp_path}


def run(frozen: list[str], tmp: Path) -> subprocess.CompletedProcess:
    req = tmp / "frozen.txt"
    req.write_text("\n".join(frozen) + "\n")
    return subprocess.run([sys.executable, "-I", str(SCRIPT), str(req), str(tmp / "siblings")], capture_output=True,
                          text=True, env=GIT_ENV)


def test_an_editable_sibling_installs_from_its_merged_branch_not_the_checkout(sibling):
    out = run([f"-e file://{sibling['checkout']}", "numpy==2.1.0"], sibling["tmp"])
    assert out.returncode == 0, out.stderr
    lines = out.stdout.splitlines()
    assert lines[1] == "numpy==2.1.0"
    installed = Path(lines[0])
    assert installed == sibling["tmp"] / "siblings" / "kitesforu-lib"
    assert (installed / "version.txt").read_text() == "merged"
    assert f"kitesforu-lib {sibling['merged']} origin/main" in out.stderr
    # The shared checkout is left exactly as it was.
    assert git(sibling["checkout"], "branch", "--show-current") == "feat/unmerged"
    assert (sibling["checkout"] / "version.txt").read_text() == "uncommitted edit"


def test_origin_is_fetched_first(sibling):
    """A merge that landed on origin after the checkout last fetched is what gets installed."""
    other = sibling["tmp"] / "other"
    subprocess.run(["git", "clone", "-q", str(sibling["origin"]), str(other)], check=True, capture_output=True)
    newer = commit(other, "version.txt", "merged later")
    git(other, "push", "-q", "origin", "main")
    out = run([f"-e file://{sibling['checkout']}"], sibling["tmp"])
    assert out.returncode == 0, out.stderr
    assert (Path(out.stdout.strip()) / "version.txt").read_text() == "merged later"
    assert f"kitesforu-lib {newer} origin/main" in out.stderr


def test_a_sibling_with_no_branch_on_origin_installs_nothing(tmp_path):
    lonely = tmp_path / "kitesforu-lonely"
    subprocess.run(["git", "init", "-q", "-b", "main", str(lonely)], check=True)
    commit(lonely, "f", "local only")
    out = run([f"-e file://{lonely}"], tmp_path)
    assert out.returncode == 2
    assert "no default branch on origin" in out.stderr
    assert not out.stdout.strip()


def test_lines_that_are_not_editable_checkouts_pass_through(tmp_path):
    frozen = ["pydantic==2.9.2", "-e git+https://example.invalid/x.git#egg=x", "kitesforu-decider @ file:///tmp/wheel"]
    out = run(frozen, tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == frozen
