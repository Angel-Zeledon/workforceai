#!/usr/bin/env bash
# Runs the whole app in Docker for a browser check: Postgres (wfai-pg), backend, agent runtime in SIMULATION
# (no model calls), the production frontend build and a Caddy proxy in front (same origin, like production).
# The browser (Playwright) reaches it at http://wfai-e2e-proxy inside the wfai-test network, or on the Mac at
# http://localhost:58080.  Usage: stack.sh up | down | logs <be|fe|rt|proxy>
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
NET=wfai-test
GO_IMG=golang:1.26-bookworm; PY_IMG=python:3.12.9-slim; NODE_IMG=node:24-bookworm-slim
DB=wfai_e2e
up() {
  "$ROOT/scripts/dev/dtest.sh" pg-up
  docker exec wfai-pg psql -U postgres -qc "DROP DATABASE IF EXISTS $DB WITH (FORCE)" -qc "CREATE DATABASE $DB OWNER wfai_test" >/dev/null
  docker rm -f wfai-e2e-rt wfai-e2e-be wfai-e2e-fe wfai-e2e-proxy >/dev/null 2>&1 || true
  docker run -d --name wfai-e2e-rt --network $NET -v "$ROOT":/repo -w /repo/agent-runtime -v wfai-pyvenv-e2e:/venv \
    -e SIMULATION=true -e RUNTIME_TOKEN=e2e-runtime-token-0123456789 $PY_IMG bash -c \
    "[ -x /venv/bin/python ] || python -m venv /venv; /venv/bin/pip install -q -r requirements.txt -c constraints.txt && exec /venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000" >/dev/null
  docker run -d --name wfai-e2e-be --network $NET -v "$ROOT":/src -w /src/backend \
    -v wfai-gomod:/go/pkg/mod -v wfai-gocache:/root/.cache/go-build \
    -e DATABASE_URL="postgres://wfai_test:wfai-test-Secret-4821@wfai-pg:5432/$DB?sslmode=disable" \
    -e RUNTIME_URL=http://wfai-e2e-rt:8000 -e RUNTIME_TOKEN=e2e-runtime-token-0123456789 \
    -e AUTH_ENABLED=true -e JWT_SECRET=e2e-only-jwt-secret-0123456789abcdef0123456789 \
    -e TRIAL_ENABLED=true -e TRIAL_PER_IP_PER_DAY=1000 -e TRIAL_GLOBAL_PER_DAY=1000 \
    -e ALLOWED_ORIGINS=http://wfai-e2e-proxy,http://localhost:58080 -e UI_BASE_URL=http://localhost:58080 \
    -e CONNECTIONS_KEK=ZTJlLW9ubHkta2V5LTAxMjM0NTY3ODlhYmNkZWYwMTI= \
    -e AUTH_COOKIE_SECURE=false -e PORT=8080 -e PLANS=off \
    $GO_IMG bash -c "go build -o /tmp/server ./cmd/server && exec /tmp/server" >/dev/null
  docker run -d --name wfai-e2e-fe --network $NET -v "$ROOT":/repo -w /repo/frontend -v wfai-nm-e2e:/repo/frontend/node_modules \
    -e NEXT_TELEMETRY_DISABLED=1 -e NEXT_DIST_DIR=.next-e2e $NODE_IMG bash -c \
    "[ -f node_modules/.ok ] && cmp -s package-lock.json node_modules/.ok || { npm ci --no-audit --no-fund >/dev/null && cp package-lock.json node_modules/.ok; }; npx next build && exec npx next start -p 3000" >/dev/null
  docker run -d --name wfai-e2e-proxy --network $NET -p 58080:80 -v "$ROOT/scripts/dev/e2e/Caddyfile":/etc/caddy/Caddyfile:ro caddy:2-alpine >/dev/null
  echo "waiting for backend and frontend…"
  for i in $(seq 1 240); do
    be=$(docker run --rm --network $NET curlimages/curl -s -o /dev/null -w '%{http_code}' http://wfai-e2e-be:8080/healthz || true)
    fe=$(docker run --rm --network $NET curlimages/curl -s -o /dev/null -w '%{http_code}' http://wfai-e2e-fe:3000/ || true)
    [ "$be" = 200 ] && [ "$fe" != 000 ] && { echo "ready: backend $be, frontend $fe"; return 0; }
    for c in wfai-e2e-be wfai-e2e-fe wfai-e2e-rt; do docker ps --format '{{.Names}}' | grep -qx $c || { echo "$c stopped:"; docker logs --tail 40 $c; return 1; }; done
    sleep 5
  done
  echo "timeout"; return 1
}
case "${1:-}" in
  up) up ;;
  down) docker rm -f wfai-e2e-rt wfai-e2e-be wfai-e2e-fe wfai-e2e-proxy >/dev/null 2>&1 || true ;;
  logs) docker logs --tail "${3:-80}" "wfai-e2e-$2" ;;
  *) sed -n '2,5p' "$0"; exit 2 ;;
esac
