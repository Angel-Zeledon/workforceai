#!/bin/bash
# run-node.sh <worktree> <label> <app dir, e.g. apps/web> "<commands>"   -> logs/<label>.txt (committed HEAD)
set -uo pipefail
WT=${1:?}; LABEL=${2:?}; APP=${3:?}; CMDS=${4:?}; HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/slot.sh"; acquire_node; acquire_slot; trap 'release_slot; rm -rf "$SLOTDIR/node"' EXIT
LOG="$HERE/logs/$LABEL.txt"
echo "LABEL $LABEL  HEAD $(git -C "$WT" rev-parse --short HEAD)  $(date)  $APP: $CMDS" > "$LOG"
git -C "$WT" archive HEAD | docker run --rm -i --memory 3500m -e NODE_OPTIONS=--max-old-space-size=3072 --name "node-$LABEL" -v mymlflow-npm-cache:/root/.npm -e CI=true \
  node:22 bash -c "mkdir -p /src && cd /src && tar xf - && cd $APP && npm ci --no-audit --no-fund >/dev/null && $CMDS" >> "$LOG" 2>&1
RC=$?; echo "EXIT $RC" >> "$LOG"; tail -3 "$LOG"; exit $RC
