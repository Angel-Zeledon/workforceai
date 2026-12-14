#!/bin/bash
# run.sh <worktree> <label> [2x|3x|"<pip spec>"]  -> logs/conf-<label>.txt ; checks the working tree of <worktree>.
# Starts our server (test image, SQLite) and the throwaway client image on a private Docker network, runs the
# black-box script, prints the verdict, removes everything. Needs docker only; nothing is installed on the host.
set -uo pipefail
WT=${1:?worktree}; LABEL=${2:?label}; WHICH=${3:-3x}
HERE=$(cd "$(dirname "$0")" && pwd)
TESTRIG=${TESTRIG:-$(cd "$HERE/.." && pwd)}
case "$WHICH" in 2x) SPEC='mlflow>=2.17,<3';; 3x) SPEC='mlflow>=3,<4';; *) SPEC="$WHICH";; esac
TAGC="mymlflow-conf-client:$(echo "$SPEC" | tr -c 'a-zA-Z0-9\n' '_')"
LOG="$HERE/../logs/conf-$LABEL.txt"; mkdir -p "$(dirname "$LOG")"
NET="conf-$LABEL"; SRV="conf-srv-$LABEL"
source "$TESTRIG/slot.sh"; acquire_slot
TAG=$("$TESTRIG/build-py.sh" "$WT") || exit 9
docker image inspect "$TAGC" >/dev/null 2>&1 || docker build -q -t "$TAGC" --build-arg "MLFLOW_SPEC=$SPEC" "$HERE" >&2
cleanup() { docker rm -f "$SRV" >/dev/null 2>&1; docker network rm "$NET" >/dev/null 2>&1; }
trap 'cleanup; release_slot' EXIT
cleanup; docker network create "$NET" >/dev/null
echo "LABEL $LABEL HEAD $(git -C "$WT" rev-parse --short HEAD) client=$SPEC $(date)" > "$LOG"
# the working tree (tracked + untracked, not ignored) is what is checked, so a fix can be tried before it is committed
docker create --name "$SRV" --network "$NET" --network-alias server --memory 2500m "$TAG" bash -c \
  "cd /src && uv sync --frozen --inexact --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text -q && python handoff/testrig/conformance/serve.py 8020" >/dev/null
(cd "$WT" && git ls-files -co --exclude-standard -z | while IFS= read -r -d '' f; do [ -e "$f" ] && printf '%s\0' "$f"; done \
  | COPYFILE_DISABLE=1 tar --no-xattrs --null -cf - -T - -s ',^,src/,' 2>/dev/null || true) | docker cp - "$SRV:/" 
docker start "$SRV" >/dev/null
for i in $(seq 1 180); do
  docker run --rm --network "$NET" --entrypoint python "$TAGC" -c "import urllib.request as u;u.urlopen('http://server:8020/healthz',timeout=2)" >/dev/null 2>&1 && break
  sleep 2
done
docker run --rm --network "$NET" -v "$HERE/conformance.py:/conf/conformance.py:ro" -e CONF_URL=http://server:8020 -e "CONF_TARGETS=${CONF_TARGETS:-}" "$TAGC" >> "$LOG" 2>&1
RC=$?
docker logs "$SRV" 2>&1 | tail -n ${SERVER_LOG_LINES:-150} > "$HERE/../logs/conf-$LABEL-server.txt"
echo "EXIT $RC" >> "$LOG"; tail -25 "$LOG"; exit $RC
