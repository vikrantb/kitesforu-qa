"""The suite venv installs each sibling library (schemas, audiocore, covercore, motioncore) as production installs it.

``scripts/run-suite.sh --provision`` copies the workers venv's package list, where those siblings are editable installs
of the shared checkouts. Production installs the newest published wheel the workers requirement allows, and a checkout
can differ from it (audiocore's published 0.2.2 came from a branch master never had). ``scripts/sibling_sources.py``
swaps each editable sibling for that wheel. A stub ``gcloud`` stands in for the registry; no network.
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sibling_sources.py"

STUB = r"""#!/usr/bin/env bash
# artifacts versions list --package P ...   -> $REG/P/versions (missing: exit 1)
# artifacts files download P/WHEEL --destination D ...  -> writes D/P%2FWHEEL when $REG/P/WHEEL exists
echo "$*" >> "$REG/calls"
case "$2 $3" in
  "versions list") cat "$REG/$5/versions" 2>/dev/null || { echo "PERMISSION_DENIED" >&2; exit 1; } ;;
  "files download")
    pkg="${4%%/*}"; whl="${4#*/}"
    [ -f "$REG/$pkg/$whl" ] || { echo "NOT_FOUND" >&2; exit 1; }
    cp "$REG/$pkg/$whl" "$6/$pkg%2F$whl" ;;
  *) echo "stub gcloud: unexpected $*" >&2; exit 9 ;;
esac
"""


@pytest.fixture
def registry(tmp_path: Path):
    bin_dir, reg = tmp_path / "bin", tmp_path / "reg"
    bin_dir.mkdir()
    reg.mkdir()
    (bin_dir / "gcloud").write_text(STUB)
    (bin_dir / "gcloud").chmod(0o755 | stat.S_IEXEC)

    def publish(package: str, *versions: str) -> None:
        (reg / package).mkdir(exist_ok=True)
        (reg / package / "versions").write_text("\n".join(versions) + "\n")
        for v in versions:
            (reg / package / f"{package.replace('-', '_')}-{v}-py3-none-any.whl").write_text(f"{package} {v}")

    return {"bin": bin_dir, "reg": reg, "publish": publish, "tmp": tmp_path}


def checkout(tmp: Path, package: str, version: str) -> Path:
    """A sibling checkout whose own pyproject says ``version``: what the workers venv installs editable."""
    path = tmp / "checkouts" / package
    path.mkdir(parents=True)
    (path / "pyproject.toml").write_text(f'[project]\nname = "{package}"\nversion = "{version}"\n')
    return path


def run(registry: dict, frozen: list[str], workers_requirements: str) -> subprocess.CompletedProcess:
    tmp = registry["tmp"]
    (tmp / "frozen.txt").write_text("\n".join(frozen) + "\n")
    (tmp / "requirements.txt").write_text(workers_requirements)
    env = {**os.environ, "PATH": f"{registry['bin']}{os.pathsep}{os.environ['PATH']}", "REG": str(registry["reg"])}
    return subprocess.run([sys.executable, "-I", str(SCRIPT), str(tmp / "frozen.txt"), str(tmp / "requirements.txt"),
                           str(tmp / "wheels")], capture_output=True, text=True, env=env)


def test_an_editable_sibling_becomes_the_newest_published_wheel_the_requirement_allows(registry):
    """schemas' checkout says 2.90.0 and 2.99.0 is published, but the requirement excludes it: production gets 2.88.0."""
    registry["publish"]("kitesforu-schemas", "2.87.0", "2.88.0", "2.99.0")
    sibling = checkout(registry["tmp"], "kitesforu-schemas", "2.90.0")
    out = run(registry, [f"-e file://{sibling}", "numpy==2.1.0"],
              "kitesforu-schemas>=2.85.0,!=2.99.0  # why\nnumpy==2.1.0\n")
    assert out.returncode == 0, out.stderr
    wheel, numpy = out.stdout.splitlines()
    assert numpy == "numpy==2.1.0"
    assert Path(wheel) == registry["tmp"] / "wheels" / "kitesforu_schemas-2.88.0-py3-none-any.whl"
    assert Path(wheel).read_text() == "kitesforu-schemas 2.88.0"
    assert "kitesforu-schemas 2.88.0 (required !=2.99.0,>=2.85.0)" in out.stderr


def test_the_checkouts_own_version_never_decides(registry):
    """audiocore's checkout and the registry agree on 0.2.2 only by name; the wheel is what installs, not the tree."""
    registry["publish"]("kitesforu-audiocore", "0.2.1", "0.2.2")
    sibling = checkout(registry["tmp"], "kitesforu-audiocore", "0.2.1")
    out = run(registry, [f"-e file://{sibling}"], "kitesforu-audiocore>=0.2.2\n")
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().endswith("kitesforu_audiocore-0.2.2-py3-none-any.whl")
    assert str(sibling) not in out.stdout


def test_an_unreadable_registry_installs_nothing(registry):
    sibling = checkout(registry["tmp"], "kitesforu-motioncore", "0.1.0")
    out = run(registry, [f"-e file://{sibling}"], "kitesforu-motioncore>=0.1.0\n")
    assert out.returncode == 2
    assert "versions could not be read" in out.stderr
    assert not out.stdout.strip()


def test_no_published_version_satisfies_the_requirement(registry):
    registry["publish"]("kitesforu-covercore", "0.10.0")
    sibling = checkout(registry["tmp"], "kitesforu-covercore", "0.11.0")
    out = run(registry, [f"-e file://{sibling}"], "kitesforu-covercore>=0.10.3\n")
    assert out.returncode == 2
    assert "none of ['0.10.0'] satisfies kitesforu-covercore>=0.10.3" in out.stderr


def test_lines_that_are_not_editable_checkouts_pass_through_without_a_registry_call(registry):
    frozen = ["pydantic==2.9.2", "-e git+https://example.invalid/x.git#egg=x", "kitesforu-decider @ file:///tmp/wheel"]
    out = run(registry, frozen, "pydantic==2.9.2\n")
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == frozen
    assert not (registry["reg"] / "calls").exists()
