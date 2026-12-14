#!/bin/bash
# run-sh.sh <worktree> <label> <network|-> "<bash commands>"  -> logs/<label>.txt ; COMMITTED HEAD in /src,
# uv env synced like run-py.sh (so `alembic`, `pycaret-server`, python all work). Uses a slot.
set -uo pipefail
WT=${1:?}; LABEL=${2:?}; NETN=${3:?}; CMDS=${4:?}; HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/slot.sh"; acquire_slot
source "$HERE/extras.sh"
TAG=$("$HERE/build-py.sh" "$WT") || exit 9
LOG="$HERE/logs/$LABEL.txt"; NET=""; [ "$NETN" != "-" ] && NET="--network $NETN"
echo "LABEL $LABEL  HEAD $(git -C "$WT" rev-parse --short HEAD)  $(date)  cmds: $CMDS" > "$LOG"
git -C "$WT" archive HEAD | docker run --rm -i --memory 2500m $NET --name "sh-$LABEL" "$TAG" bash -c \
  "mkdir -p /src && cd /src && tar xf - && uv sync --frozen --inexact $UV_EXTRAS -q && set -e && $CMDS" >> "$LOG" 2>&1
RC=$?; echo "EXIT $RC" >> "$LOG"; tail -3 "$LOG"; exit $RC
