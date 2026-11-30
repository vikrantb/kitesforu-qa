#!/usr/bin/env python3
"""Rewrite a frozen requirement list so each editable sibling library installs from its merged default branch.

The workers venv installs kitesforu-schemas, -audiocore, -covercore and -motioncore editable from the shared sibling
checkouts, and a shared checkout can sit on any branch with any uncommitted edit. The qa suite venv must hold what is
merged, so each ``-e file://<checkout>`` line becomes a ``git archive`` of that repo's default branch on origin,
fetched first and written to ``<out dir>/<repo name>``. Every other line passes through unchanged.

usage: sibling_sources.py <frozen requirements> <out dir>
  stdout: the rewritten requirement list
  stderr: one ``<repo name> <sha> origin/<branch>`` line per sibling (and a line for a fetch that failed)
Exit 2 when a sibling's default branch on origin cannot be read: there is nothing merged to install.
"""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import unquote, urlparse


class SiblingUnreadable(Exception):
    pass


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True)


def default_branch(repo: Path) -> str | None:
    """origin's HEAD branch when the clone knows it, else main, else master; None when origin has none of them."""
    head = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if head.returncode == 0 and head.stdout.strip():
        return head.stdout.decode().strip().removeprefix("origin/")
    for branch in ("main", "master"):
        if _git(repo, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}").returncode == 0:
            return branch
    return None


def archive_merged(repo: Path, out_dir: Path, log=sys.stderr) -> Path:
    """Fetch ``repo``'s origin, write its default branch's tree to ``out_dir/<repo name>``, and return that path."""
    if _git(repo, "fetch", "-q", "origin").returncode != 0:
        print(f"{repo.name}: fetch failed; using the origin refs this clone already has", file=log)
    branch = default_branch(repo)
    sha = _git(repo, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}^{{commit}}") if branch else None
    if sha is None or sha.returncode != 0:
        raise SiblingUnreadable(f"{repo}: no default branch on origin to install from")
    commit = sha.stdout.decode().strip()
    tar = _git(repo, "archive", "--format=tar", commit)
    if tar.returncode != 0 or not tar.stdout:
        raise SiblingUnreadable(f"{repo}: git archive {commit} failed")
    dest = out_dir / repo.name
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(tar.stdout), mode="r:") as archive:
        archive.extractall(dest, filter="data")
    print(f"{repo.name} {commit} origin/{branch}", file=log)
    return dest


def editable_checkout(line: str) -> Path | None:
    """The checkout an ``-e file://...`` requirement line installs from, or None for any other line."""
    text = line.strip()
    if not text.startswith("-e "):
        return None
    url = urlparse(text[3:].strip())
    return Path(unquote(url.path)) if url.scheme == "file" else None


def rewrite(lines: list[str], out_dir: Path, log=sys.stderr) -> list[str]:
    rewritten = []
    for line in lines:
        checkout = editable_checkout(line)
        rewritten.append(str(archive_merged(checkout, out_dir, log)) if checkout else line)
    return rewritten


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: sibling_sources.py <frozen requirements> <out dir>", file=sys.stderr)
        return 2
    lines = Path(argv[1]).read_text().splitlines()
    try:
        print("\n".join(rewrite(lines, Path(argv[2]))))
    except SiblingUnreadable as e:
        print(f"sibling_sources: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
