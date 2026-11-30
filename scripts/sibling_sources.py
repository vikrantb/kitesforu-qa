#!/usr/bin/env python3
"""Say which release of each sibling library the workers image installs, and install the suite's siblings as it does.

The workers venv installs kitesforu-schemas, -audiocore, -covercore and -motioncore editable from the shared sibling
checkouts. The image installs each from the private registry instead, at the exact release workers' ``constraints.txt``
pins (the Dockerfile installs with ``-c constraints.txt``), which also meets its ``requirements.txt``. That pin can be
older than the newest release the requirement allows: a sibling is published before workers moves its pin. A checkout
can differ from the wheel either way: audiocore's 0.2.2 was published from a branch master never had, and motioncore's
checkout holds a commit never published. So each ``-e file://<checkout>`` line becomes the pinned wheel, downloaded
from the registry; every other line passes through unchanged.

usage: sibling_sources.py <frozen requirements> <workers requirements> <workers constraints> <out dir>
  stdout: the rewritten requirement list
  stderr: one ``<package> <version> (pinned <pin>, required <spec>)`` line per sibling
  Exit 2 when the image pins no release of a sibling, its published versions cannot be read, or none is the pin.
usage: sibling_sources.py --check <siblings record> <workers requirements> <workers constraints>
  stderr: one line per sibling in the record (the stderr above) whose version is not the one these pin or require
  Exit 0 when every sibling is, 1 when one is not, 2 when the record holds a line that is not a sibling version.
"""
from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlparse

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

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


def _required(requirement: Requirement | None) -> str:
    return str(requirement.specifier) if requirement else "any"


def published_wheel(package: str, requirement: Requirement | None, pin: Requirement | None, out_dir: Path,
                    log=sys.stderr) -> Path:
    """Download the published version of ``package`` that the image's ``pin`` names and ``requirement`` allows, and
    return the wheel's path. An image with no pin for it installs nothing, so neither does the suite."""
    if pin is None:
        raise SiblingUnresolved(f"{package}: workers' constraints.txt pins no {package}, so the image installs none")
    listed = _gcloud("versions", "list", "--package", package, "--format=value(name)")
    if listed.returncode != 0:
        raise SiblingUnresolved(f"{package}: the registry's versions could not be read ({listed.stderr.strip()[:200]})")
    versions = sorted((Version(v) for v in listed.stdout.split()), reverse=True)
    allowed = [v for v in versions if pin.specifier.contains(v, prereleases=True)
               and (requirement is None or requirement.specifier.contains(v, prereleases=True))]
    if not allowed:
        raise SiblingUnresolved(f"{package}: none of {[str(v) for v in versions]} is the pinned {pin.specifier} "
                                f"(required {_required(requirement)})")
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
    print(f"{package} {version} (pinned {pin.specifier}, required {_required(requirement)})", file=log)
    return path


def rewrite(lines: list[str], specs: dict[str, Requirement], pins: dict[str, Requirement], out_dir: Path,
            log=sys.stderr) -> list[str]:
    rewritten = []
    for line in lines:
        checkout = editable_checkout(line)
        if checkout is None:
            rewritten.append(line)
            continue
        package = tomllib.loads((checkout / "pyproject.toml").read_text())["project"]["name"]
        name = canonicalize_name(package)
        rewritten.append(str(published_wheel(package, specs.get(name), pins.get(name), out_dir, log)))
    return rewritten


def drifted(record: list[str], specs: dict[str, Requirement], pins: dict[str, Requirement]) -> list[str]:
    """One line per sibling in a provision's record (``<package> <version> (...)``) whose version the producer no
    longer pins or requires. Raises SiblingUnresolved on a line that is not a sibling version."""
    lines = []
    for raw in record:
        if not raw.strip():
            continue
        try:
            package, version = raw.split()[:2]
            installed = Version(version)
        except (ValueError, InvalidVersion) as exc:
            raise SiblingUnresolved(f"{raw.strip()[:120]!r} is not a sibling version") from exc
        name = canonicalize_name(package)
        pin, requirement = pins.get(name), specs.get(name)
        if (pin is not None and not pin.specifier.contains(installed, prereleases=True)) or (
                requirement is not None and not requirement.specifier.contains(installed, prereleases=True)):
            lines.append(f"{package} {version} is installed, but the producer pins "
                         f"{pin.specifier if pin else 'nothing'} (required {_required(requirement)}): "
                         "re-run scripts/run-suite.sh --provision")
    return lines


def main(argv: list[str]) -> int:
    if len(argv) == 5 and argv[1] == "--check":
        try:
            lines = drifted(Path(argv[2]).read_text().splitlines(), required_specs(Path(argv[3]).read_text()),
                            required_specs(Path(argv[4]).read_text()))
        except (OSError, UnicodeDecodeError, SiblingUnresolved, InvalidRequirement) as e:
            print(f"sibling_sources: the siblings could not be checked: {e}", file=sys.stderr)
            return 2
        for line in lines:
            print(line, file=sys.stderr)
        return 1 if lines else 0
    if len(argv) != 5:
        print("usage: sibling_sources.py <frozen requirements> <workers requirements> <workers constraints> <out dir>"
              "\n       sibling_sources.py --check <siblings record> <workers requirements> <workers constraints>",
              file=sys.stderr)
        return 2
    lines = Path(argv[1]).read_text().splitlines()
    specs = required_specs(Path(argv[2]).read_text())
    pins = required_specs(Path(argv[3]).read_text())
    try:
        print("\n".join(rewrite(lines, specs, pins, Path(argv[4]))))
    except SiblingUnresolved as e:
        print(f"sibling_sources: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
