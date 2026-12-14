#!/bin/bash
# image-smoke.sh <worktree> [--ui] [--keep] [--no-build] [--dataset blood.csv --target Class] [--timeout 600]
#
# Builds the PRODUCTION images from `git archive HEAD` of <worktree> (infra/docker/Dockerfile.api -> mymlflow-api:smoke,
# Dockerfile.ui -> mymlflow-ui:smoke), starts postgres + redis + migrate + api + worker + web on an isolated docker network
# (env mirrors infra/docker/docker-compose.prod.yml; throwaway secrets), then drives the REAL flow through the web nginx:
# health, bootstrap admin, login, upload dataset, compare run, wait (worker), promote + deploy best trial, predict.
# --ui additionally runs pw-smoke.mjs (login through the form, main pages) in a Playwright container; shots in logs/.
# Prints PASS/FAIL per step and a final verdict; exit 1 on any FAIL. Tears everything down (also on Ctrl-C) unless --keep.
# Uses one slot of the shared slot system for the whole run (the stack runs api + worker + 3 small containers).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
WT=${1:?usage: image-smoke.sh <worktree> [--ui] [--keep] [--no-build] [--dataset F --target C] [--timeout S]}; shift
UI=0; KEEP=0; BUILD=1; DS=blood.csv; TARGET=Class; TMO=600
while [ $# -gt 0 ]; do case "$1" in
  --ui) UI=1; shift;; --keep) KEEP=1; shift;; --no-build) BUILD=0; shift;;
  --dataset) DS=$2; shift 2;; --target) TARGET=$2; shift 2;; --timeout) TMO=$2; shift 2;;
  *) echo "unknown option $1"; exit 2;; esac; done
PW_VERSION=${PW_VERSION:-1.49.1}
source "$HERE/slot.sh"; acquire_slot
ID=smk$$; NET=$ID-net; VOL=$ID-artifacts
LOGDIR="$HERE/logs/image-smoke"; mkdir -p "$LOGDIR"; LOG="$LOGDIR/run.txt"; : > "$LOG"
CTX=$(mktemp -d); T0=$(date +%s); FAILS=0; RESULTS=()
say() { echo "$*" | tee -a "$LOG"; }
rec() { # name PASS|FAIL detail
  RESULTS+=("$2  $1${3:+  -- $3}"); say "[$(( $(date +%s) - T0 ))s] $2  $1${3:+  -- $3}"; [ "$2" = FAIL ] && FAILS=$((FAILS+1)); return 0; }
teardown() {
  if [ "$KEEP" = 1 ]; then say "kept: network $NET (containers $ID-*), volume $VOL; remove with: docker rm -f \$(docker ps -aq -f name=$ID-); docker network rm $NET; docker volume rm $VOL"; else
    for n in pg redis api worker web; do docker logs "$ID-$n" > "$LOGDIR/$n.log" 2>&1; done
    docker rm -f $ID-pg $ID-redis $ID-api $ID-worker $ID-web >/dev/null 2>&1
    docker network rm $NET >/dev/null 2>&1; docker volume rm $VOL >/dev/null 2>&1; fi
  rm -rf "$CTX"; release_slot; }
trap 'teardown; exit 130' INT TERM
final() { teardown; say; say "==== image-smoke ($(( $(date +%s) - T0 ))s) on $(git -C "$WT" rev-parse --short HEAD) ===="; printf '%s\n' "${RESULTS[@]}"
  if [ $FAILS -eq 0 ]; then say "VERDICT: PASS"; exit 0; else say "VERDICT: FAIL ($FAILS)"; say "container logs: $LOGDIR/*.log"; exit 1; fi; }

rnd() { openssl rand -hex 24; }
SMOKEPW="Sm0ke-$(rnd | cut -c1-14)"; PGPW=$(rnd); JWT=$(rnd); FKEY=$(openssl rand -base64 32 | tr '+/' '-_')   # Fernet key = urlsafe base64 of 32 bytes

# ---- 1. build from the committed HEAD
git -C "$WT" archive HEAD | tar xf - -C "$CTX"
if [ $BUILD = 1 ]; then
  for pair in "api:Dockerfile.api" "ui:Dockerfile.ui"; do
    img=${pair%%:*}; df=${pair#*:}; t1=$(date +%s)
    if docker build -q -f "$CTX/infra/docker/$df" -t "mymlflow-$img:smoke" "$CTX" >"$LOGDIR/build-$img.log" 2>&1; then
      rec "build $df -> mymlflow-$img:smoke" PASS "$(( $(date +%s) - t1 ))s"
    else rec "build $df" FAIL "see $LOGDIR/build-$img.log: $(tail -3 "$LOGDIR/build-$img.log" | tr '\n' ' ' | cut -c1-200)"; final; fi
  done
else say "(--no-build: using existing mymlflow-*:smoke)"; fi

# ---- 2. stack
docker network create $NET >/dev/null && docker volume create $VOL >/dev/null
docker run -d --name $ID-pg --network $NET --network-alias postgres -e POSTGRES_USER=pycaret -e POSTGRES_PASSWORD=$PGPW -e POSTGRES_DB=pycaret postgres:16-alpine >/dev/null
docker run -d --name $ID-redis --network $NET --network-alias redis redis:7-alpine >/dev/null
ENVS=(-e "PYCARET_DATABASE_URL=postgresql+psycopg://pycaret:$PGPW@postgres:5432/pycaret" -e PYCARET_RUNS_BACKEND=redis
  -e PYCARET_REDIS_URL=redis://redis:6379/0 -e PYCARET_STORAGE_BACKEND=local -e PYCARET_ARTIFACT_DIR=/data/artifacts
  -e PYCARET_PUBLIC_BASE_URL=http://web:8080 -e "PYCARET_CORS_ORIGINS=[\"http://web:8080\"]"
  -e PYCARET_JWT_SECRET=$JWT -e "PYCARET_SECRETS_KEY=$FKEY" -e PYCARET_ENVIRONMENT=prod)
for i in $(seq 1 60); do docker exec $ID-pg pg_isready -U pycaret >/dev/null 2>&1 && break; sleep 1; done; sleep 3   # init restarts postgres once
t1=$(date +%s)
if docker run --rm --network $NET "${ENVS[@]}" mymlflow-api:smoke pycaret-server migrate >"$LOGDIR/migrate.log" 2>&1; then
  rec "migrate (alembic upgrade head on empty postgres)" PASS "$(( $(date +%s) - t1 ))s"
else rec "migrate" FAIL "$(tail -4 "$LOGDIR/migrate.log" | tr '\n' ' ' | cut -c1-250)"; final; fi
docker run -d --name $ID-api --network $NET --network-alias api "${ENVS[@]}" -v $VOL:/data/artifacts mymlflow-api:smoke >/dev/null
docker run -d --name $ID-worker --network $NET "${ENVS[@]}" -v $VOL:/data/artifacts mymlflow-api:smoke pycaret-server worker --queues default >/dev/null
waith() { # container secs
  for i in $(seq 1 "$2"); do s=$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null); [ "$s" = healthy ] && return 0
    [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ] || return 1; sleep 1; done; return 1; }
if waith $ID-api 240; then rec "api container healthy (/readyz)" PASS; else rec "api container healthy" FAIL "$(docker logs --tail 8 $ID-api 2>&1 | tr '\n' ' ' | cut -c1-300)"; final; fi
docker run -d --name $ID-web --network $NET --network-alias web mymlflow-ui:smoke >/dev/null
if waith $ID-web 60; then rec "web container healthy" PASS; else rec "web container healthy" FAIL "$(docker logs --tail 5 $ID-web 2>&1 | tr '\n' ' ' | cut -c1-300)"; final; fi
sleep 5
if [ "$(docker inspect -f '{{.State.Running}}' $ID-worker)" = true ] && ! docker logs $ID-worker 2>&1 | grep -q Traceback; then rec "worker running" PASS
else rec "worker running" FAIL "$(docker logs --tail 8 $ID-worker 2>&1 | tr '\n' ' ' | cut -c1-300)"; fi

# ---- 3. the real flow (python stdlib, run inside the api image on the smoke network; talks to web nginx + api)
FLOW="$LOGDIR/flow.txt"
docker run --rm --network $NET --entrypoint python -e SMOKE_PASSWORD=$SMOKEPW -v "$HERE/smoke_flow.py:/flow.py:ro" -v "$CTX/datasets:/datasets:ro" \
  mymlflow-api:smoke -I /flow.py http://web:8080 http://api:8020 "/datasets/$DS" "$TARGET" "$TMO" > "$FLOW" 2>&1
while IFS= read -r l; do case "$l" in
  "STEP "*) body=${l#STEP }; st=$(echo "$body" | grep -oE ' (PASS|FAIL)( |$)' | head -1 | tr -d ' '); name=${body%% $st*}; det=${body#*$st }
              [ "$det" = "$body" ] && det=""; rec "$name" "${st:-FAIL}" "$det";; esac; done < "$FLOW"
grep -q '^FLOW ALL OK' "$FLOW" || { grep -q '^STEP .* FAIL' "$FLOW" || rec "flow crashed" FAIL "$(tail -5 "$FLOW" | tr '\n' ' ' | cut -c1-300)"; }

# ---- 4. optional browser smoke (Playwright container, same network, logs in with the flow admin)
if [ $UI = 1 ] && [ $FAILS -eq 0 ]; then
  SH="$LOGDIR/shots"; rm -rf "$SH"; mkdir -p "$SH"; t1=$(date +%s)
  docker run --rm --network $NET --ipc=host -v "$HERE/pw-smoke.mjs:/w/pw-smoke.mjs:ro" -v "$SH:/shots" -w /tmp/pw \
    mcr.microsoft.com/playwright:v$PW_VERSION-noble bash -c "npm init -y >/dev/null && npm i --no-audit --no-fund playwright@$PW_VERSION >/dev/null 2>&1 && cp /w/pw-smoke.mjs . && node pw-smoke.mjs http://web:8080 smoke-admin@example.com $SMOKEPW /shots" > "$LOGDIR/ui.txt" 2>&1
  while IFS= read -r l; do case "$l" in "STEP "*) body=${l#STEP }; st=$(echo "$body" | grep -oE " (PASS|FAIL)( |$)" | head -1 | tr -d " "); rec "ui: ${body%% $st*}" "${st:-FAIL}" "${body#*$st }";; esac; done < "$LOGDIR/ui.txt"
  grep -q "^UI SMOKE ALL OK" "$LOGDIR/ui.txt" || [ $FAILS -gt 0 ] || rec "ui smoke crashed" FAIL "$(tail -4 "$LOGDIR/ui.txt" | tr "\n" " " | cut -c1-300)"
  say "screenshots: $SH"
fi
final
