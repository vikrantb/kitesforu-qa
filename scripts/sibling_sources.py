#!/usr/bin/env python3
"""Rewrite a frozen requirement list so each editable sibling library installs as production installs it.

The workers venv installs kitesforu-schemas, -audiocore, -covercore and -motioncore editable from the shared sibling
checkouts. Production installs each from the private registry instead: the newest published version that the workers
requirement allows (``kitesforu-schemas>=2.85.0,!=2.99.0`` resolves to 2.88.0, not to the 2.99.0 also published). A
checkout can differ from that wheel either way: audiocore's 0.2.2 was published from a branch master never had, and
motioncore's checkout holds a commit never published. So each ``-e file://<checkout>`` line becomes that wheel,
downloaded from the registry; every other line passes through unchanged.

usage: sibling_sources.py <frozen requirements> <workers requirements> <out dir>
  stdout: the rewritten requirement list
  stderr: one ``<package> <version> (required <spec>)`` line per sibling
Exit 2 when a sibling's published versions cannot be read, or none satisfies the requirement.
"""
from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlparse

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

REGISTRY = ["--project", "kitesforu-dev", "--location", "us-central1", "--repository", "kitesforu-python"]
GCLOUD_TIMEOUT_S = 120


class SiblingUnresolved(Exception):
    pass


def editable_checkout(line: str) -> Path | None:
    """The checkout an ``-e file://...`` requirement line installs from, or None for any other line."""
    text = line.strip()
    if not text.startswith("-e "):
        return None
    url = urlparse(text[3:].strip())
    return Path(unquote(url.path)) if url.scheme == "file" else None


def required_specs(requirements_text: str) -> dict[str, Requirement]:
    """The workers requirement for each package it names, by canonical name. Comments, options and blanks are skipped."""
    specs = {}
    for raw in requirements_text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        req = Requirement(line)
        specs[canonicalize_name(req.name)] = req
    return specs


def _gcloud(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["gcloud", "artifacts", *args, *REGISTRY], capture_output=True, text=True,
                              timeout=GCLOUD_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", "timed out")


def published_wheel(package: str, requirement: Requirement | None, out_dir: Path, log=sys.stderr) -> Path:
    """Download the newest published version of ``package`` that ``requirement`` allows, and return the wheel's path."""
    listed = _gcloud("versions", "list", "--package", package, "--format=value(name)")
    if listed.returncode != 0:
        raise SiblingUnresolved(f"{package}: the registry's versions could not be read ({listed.stderr.strip()[:200]})")
    versions = sorted((Version(v) for v in listed.stdout.split()), reverse=True)
    allowed = [v for v in versions if requirement is None or requirement.specifier.contains(v, prereleases=False)]
    if not allowed:
        raise SiblingUnresolved(f"{package}: none of {[str(v) for v in versions]} satisfies {requirement}")
    version = allowed[0]
    wheel = f"{package.replace('-', '_')}-{version}-py3-none-any.whl"
    out_dir.mkdir(parents=True, exist_ok=True)
    got = _gcloud("files", "download", f"{package}/{wheel}", "--destination", str(out_dir))
    # The download names the file after its URL-encoded registry path (``<package>%2F<wheel>``); pip needs the
    # wheel's own name.
    downloaded = out_dir / f"{package}%2F{wheel}"
    if got.returncode != 0 or not downloaded.is_file():
        raise SiblingUnresolved(f"{package}: {wheel} could not be downloaded ({got.stderr.strip()[:200]})")
    path = out_dir / wheel
    downloaded.replace(path)
    print(f"{package} {version} (required {requirement.specifier if requirement else 'any'})", file=log)
    return path


def rewrite(lines: list[str], specs: dict[str, Requirement], out_dir: Path, log=sys.stderr) -> list[str]:
    rewritten = []
    for line in lines:
        checkout = editable_checkout(line)
        if checkout is None:
            rewritten.append(line)
            continue
        package = tomllib.loads((checkout / "pyproject.toml").read_text())["project"]["name"]
        rewritten.append(str(published_wheel(package, specs.get(canonicalize_name(package)), out_dir, log)))
    return rewritten


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("usage: sibling_sources.py <frozen requirements> <workers requirements> <out dir>", file=sys.stderr)
        return 2
    lines = Path(argv[1]).read_text().splitlines()
    specs = required_specs(Path(argv[2]).read_text())
    try:
        print("\n".join(rewrite(lines, specs, Path(argv[3]))))
    except SiblingUnresolved as e:
        print(f"sibling_sources: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
