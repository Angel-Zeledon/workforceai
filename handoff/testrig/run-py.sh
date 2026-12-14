#!/bin/bash
# run-py.sh <worktree> <label> "<pytest args>"   -> logs/<label>.txt ; tests the COMMITTED HEAD.
# Joins network mymlflow-test (postgres at pg:5432, redis at redis:6379) when it exists.
set -uo pipefail
WT=${1:?}; LABEL=${2:?}; ARGS=${3:?}; HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/slot.sh"; acquire_slot
source "$HERE/extras.sh"
TAG=$("$HERE/build-py.sh" "$WT") || exit 9
LOG="$HERE/logs/$LABEL.txt"; NET=""
docker network inspect mymlflow-test >/dev/null 2>&1 && NET="--network mymlflow-test"
{ echo "LABEL $LABEL  HEAD $(git -C "$WT" rev-parse --short HEAD)  $(date)  args: $ARGS"; } > "$LOG"
git -C "$WT" archive HEAD | docker run --rm -i --memory 2500m $NET --name "py-$LABEL" -e PYTEST_ADDOPTS="${PYTEST_ADDOPTS:-}" \
  -e TEST_PG_URL=postgresql+psycopg://test:test@pg:5432/test -e TEST_REDIS_URL=redis://redis:6379/0 \
  "$TAG" bash -c "mkdir -p /src && cd /src && tar xf - && uv sync --frozen --inexact $UV_EXTRAS -q && python -m pytest $ARGS" >> "$LOG" 2>&1
RC=$?; echo "EXIT $RC" >> "$LOG"; tail -3 "$LOG"; exit $RC
