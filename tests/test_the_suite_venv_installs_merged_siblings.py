"""The suite venv installs each sibling library (schemas, audiocore, covercore, motioncore) as production installs it.

``scripts/run-suite.sh --provision`` copies the workers venv's package list, where those siblings are editable installs
of the shared checkouts. The workers image installs the exact release its ``constraints.txt`` pins, which can be older
than the newest one its ``requirements.txt`` allows (a sibling is published before workers moves its pin), and a
checkout can differ from both (audiocore's published 0.2.2 came from a branch master never had).
``scripts/sibling_sources.py`` swaps each editable sibling for the pinned wheel, and every run warns when the producer
it archives pins other versions than the venv holds. Provisioning reads the registry before it removes the old venv,
and a venv that cannot run pytest is a run that did not happen (exit 2). Stubs stand in for ``gcloud`` and ``uv``; no
network.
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


def run(registry: dict, frozen: list[str], workers_requirements: str, workers_constraints: str
        ) -> subprocess.CompletedProcess:
    tmp = registry["tmp"]
    (tmp / "frozen.txt").write_text("\n".join(frozen) + "\n")
    (tmp / "requirements.txt").write_text(workers_requirements)
    (tmp / "constraints.txt").write_text(workers_constraints)
    env = {**os.environ, "PATH": f"{registry['bin']}{os.pathsep}{os.environ['PATH']}", "REG": str(registry["reg"])}
    return subprocess.run([sys.executable, "-I", str(SCRIPT), str(tmp / "frozen.txt"), str(tmp / "requirements.txt"),
                           str(tmp / "constraints.txt"), str(tmp / "wheels")], capture_output=True, text=True, env=env)


def test_an_editable_sibling_becomes_the_wheel_the_image_pins_not_the_newest_the_requirement_allows(registry):
    """schemas' checkout says 2.90.0, 2.89.0 is published and allowed, but the image pins 2.88.0: that is what it
    installs, so that is what the suite installs."""
    registry["publish"]("kitesforu-schemas", "2.87.0", "2.88.0", "2.89.0", "2.99.0")
    sibling = checkout(registry["tmp"], "kitesforu-schemas", "2.90.0")
    out = run(registry, [f"-e file://{sibling}", "numpy==2.1.0"],
              "kitesforu-schemas>=2.85.0,!=2.99.0  # why\nnumpy==2.1.0\n",
              "# the image's exact set\nkitesforu-schemas==2.88.0\nnumpy==2.1.0\n")
    assert out.returncode == 0, out.stderr
    wheel, numpy = out.stdout.splitlines()
    assert numpy == "numpy==2.1.0"
    assert Path(wheel) == registry["tmp"] / "wheels" / "kitesforu_schemas-2.88.0-py3-none-any.whl"
    assert Path(wheel).read_text() == "kitesforu-schemas 2.88.0"
    assert "kitesforu-schemas 2.88.0 (pinned ==2.88.0, required !=2.99.0,>=2.85.0)" in out.stderr


def test_a_sibling_the_image_does_not_pin_installs_nothing(registry):
    """The image's build refuses a package its constraints leave out, so the suite has no version to copy."""
    registry["publish"]("kitesforu-schemas", "2.88.0")
    sibling = checkout(registry["tmp"], "kitesforu-schemas", "2.88.0")
    out = run(registry, [f"-e file://{sibling}"], "kitesforu-schemas>=2.85.0\n", "numpy==2.1.0\n")
    assert out.returncode == 2
    assert "constraints.txt pins no kitesforu-schemas" in out.stderr
    assert not out.stdout.strip()


def test_the_checkouts_own_version_never_decides(registry):
    """audiocore's checkout and the registry agree on 0.2.2 only by name; the wheel is what installs, not the tree."""
    registry["publish"]("kitesforu-audiocore", "0.2.1", "0.2.2")
    sibling = checkout(registry["tmp"], "kitesforu-audiocore", "0.2.1")
    out = run(registry, [f"-e file://{sibling}"], "kitesforu-audiocore>=0.2.2\n", "kitesforu-audiocore==0.2.2\n")
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().endswith("kitesforu_audiocore-0.2.2-py3-none-any.whl")
    assert str(sibling) not in out.stdout


def test_an_unreadable_registry_installs_nothing(registry):
    sibling = checkout(registry["tmp"], "kitesforu-motioncore", "0.1.0")
    out = run(registry, [f"-e file://{sibling}"], "kitesforu-motioncore>=0.1.0\n", "kitesforu-motioncore==0.1.0\n")
    assert out.returncode == 2
    assert "versions could not be read" in out.stderr
    assert not out.stdout.strip()


def test_no_published_version_satisfies_the_requirement(registry):
    registry["publish"]("kitesforu-covercore", "0.10.0")
    sibling = checkout(registry["tmp"], "kitesforu-covercore", "0.11.0")
    out = run(registry, [f"-e file://{sibling}"], "kitesforu-covercore>=0.10.3\n", "kitesforu-covercore==0.10.3\n")
    assert out.returncode == 2
    assert "none of ['0.10.0'] is the pinned ==0.10.3 (required >=0.10.3)" in out.stderr


def test_lines_that_are_not_editable_checkouts_pass_through_without_a_registry_call(registry):
    frozen = ["pydantic==2.9.2", "-e git+https://example.invalid/x.git#egg=x", "kitesforu-decider @ file:///tmp/wheel"]
    out = run(registry, frozen, "pydantic==2.9.2\n", "pydantic==2.9.2\n")
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == frozen
    assert not (registry["reg"] / "calls").exists()


# ---- the producer a run archives may pin other siblings than the venv holds -------------------------------------

def check(tmp: Path, siblings: str, workers_requirements: str, workers_constraints: str
          ) -> subprocess.CompletedProcess:
    (tmp / "siblings.txt").write_text(siblings)
    (tmp / "requirements.txt").write_text(workers_requirements)
    (tmp / "constraints.txt").write_text(workers_constraints)
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "--check", str(tmp / "siblings.txt"),
                           str(tmp / "requirements.txt"), str(tmp / "constraints.txt")], capture_output=True, text=True)


def test_a_sibling_the_producer_no_longer_pins_is_named(tmp_path):
    out = check(tmp_path, "kitesforu-schemas 2.88.0 (pinned ==2.88.0, required >=2.88.0)\n"
                          "kitesforu-audiocore 0.2.2 (pinned ==0.2.2, required >=0.2.2)\n",
                "kitesforu-schemas>=2.89.0,!=2.99.0\nkitesforu-audiocore>=0.2.2\n",
                "kitesforu-schemas==2.89.0\nkitesforu-audiocore==0.2.2\n")
    assert out.returncode == 1
    assert out.stderr.splitlines() == [
        "kitesforu-schemas 2.88.0 is installed, but the producer pins ==2.89.0 (required !=2.99.0,>=2.89.0): "
        "re-run scripts/run-suite.sh --provision"]


def test_siblings_the_producer_still_pins_say_nothing(tmp_path):
    out = check(tmp_path, "kitesforu-schemas 2.89.0 (pinned ==2.89.0, required >=2.89.0)\n",
                "kitesforu-schemas>=2.89.0\n", "kitesforu-schemas==2.89.0\n")
    assert (out.returncode, out.stderr) == (0, "")


def test_a_siblings_record_that_is_not_versions_cannot_be_checked(tmp_path):
    out = check(tmp_path, "sibling_sources: kitesforu-schemas: the registry's versions could not be read\n",
                "kitesforu-schemas>=2.89.0\n", "kitesforu-schemas==2.89.0\n")
    assert out.returncode == 2
    assert "not a sibling version" in out.stderr


# ---- scripts/run-suite.sh, with stub uv, gcloud and venv python ----------------------------------------------------

RUN_SUITE = Path(__file__).resolve().parents[1] / "scripts" / "run-suite.sh"

UV_STUB = r"""#!/usr/bin/env bash
echo "uv $1 $2" >> "$CALLS"
case "$1 $2" in
  "pip freeze") printf '%s\n' "-e file://$SIBLING" "numpy==2.1.0" ;;
  "pip install") while [ $# -gt 0 ]; do [ "$1" = -r ] && cat "$2" >> "$CALLS"; shift; done; exit "${UV_INSTALL_RC:-0}" ;;
  "venv -q") dir="${!#}"; mkdir -p "$dir/bin"; cp "$STUB_PY" "$dir/bin/python" ;;
  *) echo "stub uv: unexpected $*" >&2; exit 9 ;;
esac
"""

#: A suite venv's interpreter: pytest is there or not (STUB_HAS_PYTEST); every other call runs the real interpreter.
PY_STUB = r"""#!/usr/bin/env bash
case "$*" in
  *"import pytest"*) [ "${STUB_HAS_PYTEST:-1}" = 1 ]; exit $? ;;
  *"-m pytest"*) [ "${STUB_HAS_PYTEST:-1}" = 1 ] && { echo "pytest ran"; exit 0; }; echo "No module named pytest" >&2; exit 1 ;;
  *"import kitesforu_schemas, librosa"*) exit 0 ;;
esac
exec "$REAL_PY" "$@"
"""


@pytest.fixture
def suite(registry):
    """A workers checkout with an origin/main (requirements, constraints, src/workers), its venv's interpreter, a
    schemas checkout installed editable, stub uv and gcloud on PATH, and a suite venv path."""
    tmp = registry["tmp"]
    workers = tmp / "workers"
    (workers / "src" / "workers").mkdir(parents=True)
    (workers / "src" / "workers" / "__init__.py").write_text("")
    (workers / "config").mkdir()
    (workers / "config" / "model_catalog.csv").write_text("model\n")
    (workers / ".venv" / "bin").mkdir(parents=True)
    # Exec'd, not linked: a venv's interpreter reached through a link outside the venv loses the venv's packages.
    (workers / ".venv" / "bin" / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (workers / ".venv" / "bin" / "python").chmod(0o755)
    git = ["git", "-C", str(workers), "-c", "user.name=t", "-c", "user.email=t@t"]

    def producer(requirements: str, constraints: str) -> str:
        (workers / "requirements.txt").write_text(requirements)
        (workers / "constraints.txt").write_text(constraints)
        subprocess.run([*git, "add", "-A"], check=True, capture_output=True)
        subprocess.run([*git, "commit", "-q", "-m", "producer"], check=True, capture_output=True)
        subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True, capture_output=True)
        return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    subprocess.run(["git", "init", "-q", str(workers)], check=True, capture_output=True)
    (registry["bin"] / "uv").write_text(UV_STUB)
    (registry["bin"] / "uv").chmod(0o755)
    (tmp / "stub-python").write_text(PY_STUB)
    (tmp / "stub-python").chmod(0o755)
    (tmp / "tmp").mkdir()
    venv = tmp / "suite-venv"
    env = {**os.environ, "PATH": f"{registry['bin']}{os.pathsep}{os.environ['PATH']}", "REG": str(registry["reg"]),
           "CALLS": str(tmp / "calls"), "SIBLING": str(checkout(tmp, "kitesforu-schemas", "2.90.0")),
           "STUB_PY": str(tmp / "stub-python"), "REAL_PY": sys.executable, "QA_SUITE_VENV": str(venv),
           "KFU_WORKERS_REPO": str(workers), "TMPDIR": str(tmp / "tmp")}
    env.pop("WORKERS_SRC", None)
    return {"env": env, "venv": venv, "producer": producer, "calls": tmp / "calls", "tmp": tmp}


def run_suite(suite: dict, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(RUN_SUITE), *args], capture_output=True, text=True, env={**suite["env"], **env},
                          timeout=120)


def make_venv(suite: dict, siblings: str) -> None:
    (suite["venv"] / "bin").mkdir(parents=True)
    (suite["venv"] / "bin" / "python").write_text((suite["tmp"] / "stub-python").read_text())
    (suite["venv"] / "bin" / "python").chmod(0o755)
    (suite["venv"] / "siblings.txt").write_text(siblings)


def test_provisioning_installs_the_sibling_the_image_pins(suite, registry):
    registry["publish"]("kitesforu-schemas", "2.88.0", "2.89.0")
    suite["producer"]("kitesforu-schemas>=2.88.0\n", "kitesforu-schemas==2.88.0\nnumpy==2.1.0\n")
    out = run_suite(suite, "--provision")
    assert out.returncode == 0, out.stdout + out.stderr
    installed = suite["calls"].read_text()
    assert "kitesforu_schemas-2.88.0-py3-none-any.whl" in installed and "2.89.0" not in installed
    assert (suite["venv"] / "siblings.txt").read_text().startswith("kitesforu-schemas 2.88.0 (pinned ==2.88.0")


def test_a_registry_that_cannot_be_read_leaves_the_working_venv_as_it_was(suite, registry):
    """Provisioning resolves every sibling before it removes the old venv: an expired login costs nothing."""
    suite["producer"]("kitesforu-schemas>=2.88.0\n", "kitesforu-schemas==2.88.0\n")
    make_venv(suite, "kitesforu-schemas 2.88.0 (pinned ==2.88.0, required >=2.88.0)\n")
    (suite["venv"] / "marker").write_text("the working venv")
    out = run_suite(suite, "--provision")
    assert out.returncode == 2, out.stdout + out.stderr
    assert "versions could not be read" in out.stderr
    assert (suite["venv"] / "marker").read_text() == "the working venv"
    assert "uv venv" not in suite["calls"].read_text() and "uv pip install" not in suite["calls"].read_text()


def test_a_venv_that_cannot_run_pytest_is_a_run_that_did_not_happen(suite):
    """A provision that stopped part-way leaves no pytest: the run says so and exits 2, never pytest's 'tests failed'."""
    sha = suite["producer"]("kitesforu-schemas>=2.88.0\n", "kitesforu-schemas==2.88.0\n")
    make_venv(suite, "kitesforu-schemas 2.88.0 (pinned ==2.88.0, required >=2.88.0)\n")
    out = run_suite(suite, "-q", "tests/test_number_spelling.py", QA_SUITE_WORKERS_REF=sha, STUB_HAS_PYTEST="0")
    assert out.returncode == 2, out.stdout + out.stderr
    assert "cannot import pytest" in out.stderr and "--provision" in out.stderr


def test_a_run_warns_when_the_producer_pins_another_sibling_than_the_venv_holds(suite):
    sha = suite["producer"]("kitesforu-schemas>=2.89.0,!=2.99.0\n", "kitesforu-schemas==2.89.0\n")
    make_venv(suite, "kitesforu-schemas 2.88.0 (pinned ==2.88.0, required >=2.88.0)\n")
    out = run_suite(suite, "-q", "tests/test_number_spelling.py", QA_SUITE_WORKERS_REF=sha)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "pytest ran" in out.stdout
    assert ("run-suite: WARNING: kitesforu-schemas 2.88.0 is installed, but the producer pins ==2.89.0 "
            "(required !=2.99.0,>=2.89.0): re-run scripts/run-suite.sh --provision") in out.stderr


def test_a_run_whose_producer_pins_what_the_venv_holds_warns_nothing(suite):
    sha = suite["producer"]("kitesforu-schemas>=2.88.0\n", "kitesforu-schemas==2.88.0\n")
    make_venv(suite, "kitesforu-schemas 2.88.0 (pinned ==2.88.0, required >=2.88.0)\n")
    out = run_suite(suite, "-q", "tests/test_number_spelling.py", QA_SUITE_WORKERS_REF=sha)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "WARNING" not in out.stderr
