#!/bin/bash
# quick.sh <pytest args...>   Fast loop for the pure science tool tests (no DB, no server app, no conftest).
# Uses the test image built for this worktree's uv.lock (handoff/testrig/build-py.sh); source is mounted read-only.
# Example: handoff/research/science-tools/quick.sh services/api/tests/test_science_stats.py -q -x
set -uo pipefail
WT=$(cd "$(dirname "$0")/../../.." && pwd)
TAG=$(/Users/angel.z/Documents/angel/mlflow/handoff/testrig/build-py.sh "$WT") || exit 9
source /Users/angel.z/Documents/angel/mlflow/handoff/testrig/slot.sh; acquire_slot
timeout 900 docker run --rm --memory 3g -v "$WT":/src:ro -w /src \
  -e PYTHONPATH=/src/services/api:/src/packages/engine -e PYTHONDONTWRITEBYTECODE=1 \
  "$TAG" python -m pytest --noconftest -p no:cacheprovider -c /dev/null --rootdir=/src/services/api "$@"
RC=$?; exit $RC
