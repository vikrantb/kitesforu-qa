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
# and can be weeks behind main. This script fetches workers and exports WORKERS_SRC as a `git archive` of origin/main
# (src/ and config/model_catalog.csv), so every run checks qa against the producer as merged, and names the sha it used.
# The same holds for the sibling libraries the workers venv installs editable from shared checkouts (schemas,
# audiocore, covercore, motioncore): provisioning installs each as the workers image does, the wheel in the private
# registry that workers' constraints.txt on origin/main pins (scripts/sibling_sources.py; needs gcloud), and records
# the versions in <venv>/siblings.txt. Every run prints them, and warns when the producer it archives pins others: the
# venv was provisioned for an older producer, so re-run --provision.
#
# Provisioning reads the registry before it removes the old venv, so an expired gcloud login leaves the working venv
# as it was; siblings.txt is written last, once the venv is whole.
#
# usage:
#   scripts/run-suite.sh --provision     build (or rebuild) the suite venv; needs uv
#   scripts/run-suite.sh [pytest args]   run the suite; e.g. `scripts/run-suite.sh -n 4`
#
# env: QA_SUITE_VENV (default ~/kfu-work/venvs/qa-suite) · KFU_WORKERS_REPO (default
#      ~/gitprojects/kitesforu/kitesforu-workers) · QA_SUITE_WORKERS_REF (default origin/main)
#
# Exit: pytest's own code on a run; 2 when the venv, its pytest or the producer tree is missing (nothing ran).
set -euo pipefail

REPO=$(cd "$(dirname "$0")/.." && pwd)
VENV="${QA_SUITE_VENV:-$HOME/kfu-work/venvs/qa-suite}"
WORKERS_REPO="${KFU_WORKERS_REPO:-$HOME/gitprojects/kitesforu/kitesforu-workers}"
WORKERS_REF="${QA_SUITE_WORKERS_REF:-origin/main}"

provision() {
  command -v uv >/dev/null || { echo "run-suite: --provision needs uv on PATH" >&2; exit 2; }
  local workers_py="$WORKERS_REPO/.venv/bin/python"
  [ -x "$workers_py" ] || { echo "run-suite: no workers venv at $workers_py to take the producer's packages from" >&2; exit 2; }
  # Global, and removed on EXIT: a RETURN trap never runs when a failed step exits the script from inside here.
  scratch=$(mktemp -d "${TMPDIR:-/tmp}/qa-suite-provision.XXXXXX")
  trap 'rm -rf "$scratch"' EXIT
  uv pip freeze --python "$workers_py" > "$scratch/frozen.txt"
  "$workers_py" - "$REPO/pyproject.toml" > "$scratch/qa.txt" <<'PY'
import sys, tomllib
project = tomllib.load(open(sys.argv[1], "rb"))["project"]
print("\n".join(project["dependencies"] + project["optional-dependencies"]["dev"]))
PY
  [ -s "$scratch/frozen.txt" ] && [ -s "$scratch/qa.txt" ] || { echo "run-suite: an empty requirement list" >&2; exit 2; }
  git -C "$WORKERS_REPO" fetch -q origin main || echo "run-suite: could not fetch workers; using its local origin/main" >&2
  for f in requirements constraints; do
    git -C "$WORKERS_REPO" show "origin/main:$f.txt" > "$scratch/workers-$f.txt" \
      || { echo "run-suite: workers origin/main has no $f.txt; $VENV is left as it was" >&2; exit 2; }
  done
  "$workers_py" -I "$REPO/scripts/sibling_sources.py" "$scratch/frozen.txt" "$scratch/workers-requirements.txt" \
    "$scratch/workers-constraints.txt" "$scratch/wheels" > "$scratch/producer.txt" 2> "$scratch/siblings.txt" \
    || { cat "$scratch/siblings.txt" >&2; echo "run-suite: the siblings could not be resolved; $VENV is left as it was" >&2; exit 2; }
  sed 's/^/run-suite: sibling /' "$scratch/siblings.txt"
  rm -rf "$VENV"
  uv venv -q --python "$("$workers_py" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')" "$VENV"
  uv pip install -q --python "$VENV/bin/python" -r "$scratch/producer.txt" -r "$scratch/qa.txt" pytest-xdist
  "$VENV/bin/python" -c 'import importlib.util, sys; sys.exit(importlib.util.find_spec("workers") is not None)' || {
    echo "run-suite: $VENV can import workers by itself; refusing (WORKERS_SRC must decide the producer)" >&2; exit 2; }
  "$VENV/bin/python" -c 'import kitesforu_schemas, librosa, numpy, pydantic, pystoi, scipy'
  cp "$scratch/siblings.txt" "$VENV/siblings.txt"
  echo "run-suite: provisioned $VENV"
}

if [ "${1:-}" = "--provision" ]; then
  provision
  exit 0
fi

PY="$VENV/bin/python"
[ -x "$PY" ] || { echo "run-suite: no suite venv at $VENV — run: scripts/run-suite.sh --provision" >&2; exit 2; }
# A provision that stopped part-way leaves no pytest; running it would read as pytest's "tests failed".
"$PY" -c 'import pytest' 2>/dev/null \
  || { echo "run-suite: $VENV cannot import pytest (a provision that did not finish?) — run: scripts/run-suite.sh --provision" >&2; exit 2; }

case "$WORKERS_REF" in
  origin/*) git -C "$WORKERS_REPO" fetch -q origin "${WORKERS_REF#origin/}" \
              || echo "run-suite: could not fetch $WORKERS_REF; using the copy $WORKERS_REPO already has" >&2 ;;
esac
sha=$(git -C "$WORKERS_REPO" rev-parse --verify --quiet "${WORKERS_REF}^{commit}") \
  || { echo "run-suite: no ref $WORKERS_REF in $WORKERS_REPO" >&2; exit 2; }
tree=$(mktemp -d "${TMPDIR:-/tmp}/qa-suite-workers.XXXXXX")
trap 'rm -rf "$tree"' EXIT
git -C "$WORKERS_REPO" archive "$sha" -- src config/model_catalog.csv | tar -x -C "$tree"
[ -f "$tree/src/workers/__init__.py" ] || { echo "run-suite: the archive of $sha holds no src/workers" >&2; exit 2; }
echo "run-suite: producer = kitesforu-workers $sha ($WORKERS_REF, $(git -C "$WORKERS_REPO" log -1 --format=%cs "$sha")); interpreter = $PY"
if [ -s "$VENV/siblings.txt" ]; then
  sed 's/^/run-suite: sibling /' "$VENV/siblings.txt"
  # The siblings were installed for the producer of their provision; the one this run archives may pin others.
  if git -C "$WORKERS_REPO" show "$sha:requirements.txt" > "$tree/requirements.txt" 2>/dev/null \
     && git -C "$WORKERS_REPO" show "$sha:constraints.txt" > "$tree/constraints.txt" 2>/dev/null; then
    drift=$("$PY" -I "$REPO/scripts/sibling_sources.py" --check "$VENV/siblings.txt" "$tree/requirements.txt" \
              "$tree/constraints.txt" 2>&1) || true
  else
    drift="the producer at $sha has no requirements.txt or constraints.txt to check the siblings against"
  fi
  [ -z "$drift" ] || printf '%s\n' "$drift" | sed 's/^/run-suite: WARNING: /' >&2
else echo "run-suite: $VENV names no sibling versions (provisioned before sibling_sources.py): re-run --provision" >&2; fi

cd "$REPO"
set +e
WORKERS_SRC="$tree/src" PYTHONDONTWRITEBYTECODE=1 "$PY" -m pytest -p no:cacheprovider "$@"
rc=$?
set -e
exit "$rc"
