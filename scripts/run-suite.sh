#!/usr/bin/env bash
# run-suite.sh — run the kitesforu-qa suite in the one interpreter that can import everything it tests.
#
# Why one interpreter: the census and mirror tests import the producer (kitesforu-workers and its runtime: pydantic,
# kitesforu_schemas, google-cloud-*), and the listen-test checks need qa's own audio stack (scipy, librosa,
# pyloudnorm, pystoi). The qa .venv held neither the producer's runtime nor scipy/librosa, and the workers .venv has
# no librosa, so no interpreter ran this suite green and every qa merge needed a waiver. The suite venv holds the
# workers venv's package set (its editable kitesforu-* libraries included) plus qa's declared dependencies.
#
# Why a fresh producer tree: the census scripts fall back to the sibling kitesforu-workers checkout, which is shared
# and can be weeks behind main. This script exports WORKERS_SRC as a `git archive` of workers origin/main (src/ and
# config/model_catalog.csv), so every run checks qa against the producer as merged, and names the sha it used.
#
# usage:
#   scripts/run-suite.sh --provision     build (or rebuild) the suite venv; needs uv
#   scripts/run-suite.sh [pytest args]   run the suite; e.g. `scripts/run-suite.sh -n 4`
#
# env: QA_SUITE_VENV (default ~/kfu-work/venvs/qa-suite) · KFU_WORKERS_REPO (default
#      ~/gitprojects/kitesforu/kitesforu-workers) · QA_SUITE_WORKERS_REF (default origin/main)
#
# Exit: pytest's own code on a run; 2 when the venv or the producer tree is missing (nothing ran).
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
VENV="${QA_SUITE_VENV:-$HOME/kfu-work/venvs/qa-suite}"
WORKERS_REPO="${KFU_WORKERS_REPO:-$HOME/gitprojects/kitesforu/kitesforu-workers}"
WORKERS_REF="${QA_SUITE_WORKERS_REF:-origin/main}"

provision() {
  command -v uv >/dev/null || { echo "run-suite: --provision needs uv on PATH" >&2; exit 2; }
  local workers_py="$WORKERS_REPO/.venv/bin/python"
  [ -x "$workers_py" ] || { echo "run-suite: no workers venv at $workers_py to take the producer's packages from" >&2; exit 2; }
  local scratch
  scratch=$(mktemp -d "${TMPDIR:-/tmp}/qa-suite-provision.XXXXXX")
  trap 'rm -rf "$scratch"' RETURN
  uv pip freeze --python "$workers_py" > "$scratch/producer.txt"
  "$workers_py" - "$REPO/pyproject.toml" > "$scratch/qa.txt" <<'PY'
import sys, tomllib
project = tomllib.load(open(sys.argv[1], "rb"))["project"]
print("\n".join(project["dependencies"] + project["optional-dependencies"]["dev"]))
PY
  [ -s "$scratch/producer.txt" ] && [ -s "$scratch/qa.txt" ] || { echo "run-suite: an empty requirement list" >&2; exit 2; }
  rm -rf "$VENV"
  uv venv -q --python "$("$workers_py" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')" "$VENV"
  uv pip install -q --python "$VENV/bin/python" -r "$scratch/producer.txt" -r "$scratch/qa.txt" pytest-xdist
  "$VENV/bin/python" -c 'import importlib.util, sys; sys.exit(importlib.util.find_spec("workers") is not None)' || {
    echo "run-suite: $VENV can import workers by itself; refusing (WORKERS_SRC must decide the producer)" >&2; exit 2; }
  "$VENV/bin/python" -c 'import kitesforu_schemas, librosa, numpy, pydantic, pystoi, scipy'
  echo "run-suite: provisioned $VENV"
}

if [ "${1:-}" = "--provision" ]; then
  provision
  exit 0
fi

PY="$VENV/bin/python"
[ -x "$PY" ] || { echo "run-suite: no suite venv at $VENV — run: scripts/run-suite.sh --provision" >&2; exit 2; }

sha=$(git -C "$WORKERS_REPO" rev-parse --verify --quiet "${WORKERS_REF}^{commit}") \
  || { echo "run-suite: no ref $WORKERS_REF in $WORKERS_REPO" >&2; exit 2; }
tree=$(mktemp -d "${TMPDIR:-/tmp}/qa-suite-workers.XXXXXX")
trap 'rm -rf "$tree"' EXIT
git -C "$WORKERS_REPO" archive "$sha" -- src config/model_catalog.csv | tar -x -C "$tree"
[ -f "$tree/src/workers/__init__.py" ] || { echo "run-suite: the archive of $sha holds no src/workers" >&2; exit 2; }
echo "run-suite: producer = kitesforu-workers $sha ($WORKERS_REF, $(git -C "$WORKERS_REPO" log -1 --format=%cs "$sha")); interpreter = $PY"

cd "$REPO"
set +e
WORKERS_SRC="$tree/src" PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest -p no:cacheprovider "$@"
rc=$?
set -e
exit "$rc"
