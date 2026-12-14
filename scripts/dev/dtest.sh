#!/usr/bin/env bash
# Runs the test suites inside Docker (Go, Python, Node, Postgres), the way the owner wants it on the dev machine.
# Works from any worktree: it mounts the checkout it lives in. Usage:
#   scripts/dev/dtest.sh pg-up                 # Postgres 16.6 (same as production) on the wfai-test network
#   scripts/dev/dtest.sh go [args...]          # go vet ./... && go test ./... (args replace "./...")
#   scripts/dev/dtest.sh gopg [args...]        # Postgres suite: fresh database per call, TEST_DATABASE_URL set
#   scripts/dev/dtest.sh gorun <cmd...>        # any command in the Go container (cwd backend/)
#   scripts/dev/dtest.sh py [pytest args...]   # agent-runtime pytest (Python 3.12.9 + constraints.txt)
#   scripts/dev/dtest.sh fe                    # frontend: test:unit, check:i18n, tsc, eslint
#   scripts/dev/dtest.sh ferun <cmd...>        # any command in the Node container (cwd frontend/)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
KEY="$(printf '%s' "$ROOT" | shasum | cut -c1-10)"
NET=wfai-test
GO_IMG=golang:1.26-bookworm
PY_IMG=python:3.12.9-slim
NODE_IMG=node:24-bookworm-slim  # node --test needs native TypeScript stripping (>= 22.18)
cmd="${1:-}"; shift || true

# At most WFAI_DTEST_SLOTS runs at once across every worktree on this machine (default 4): many agents testing in
# parallel froze the Docker VM (load > 100). A slot is a directory holding the owner's pid; a dead owner's slot is reused.
acquire_slot() {
  local dir=/tmp/wfai-dtest-slots max="${WFAI_DTEST_SLOTS:-4}" i
  mkdir -p "$dir"
  while :; do
    for i in $(seq 1 "$max"); do
      if mkdir "$dir/$i" 2>/dev/null; then
        echo $$ > "$dir/$i/pid"; SLOT="$dir/$i"; trap 'rm -rf "$SLOT"' EXIT INT TERM; return 0
      fi
      local p; p=$(cat "$dir/$i/pid" 2>/dev/null || true)
      if [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null; then rm -rf "$dir/$i"; fi
    done
    sleep 3
  done
}
case "$cmd" in go|gopg|gorun|py|fe|ferun) acquire_slot ;; esac

pg_up() {
  docker network inspect "$NET" >/dev/null 2>&1 || docker network create "$NET" >/dev/null
  if ! docker ps --format '{{.Names}}' | grep -qx wfai-pg; then
    docker rm -f wfai-pg >/dev/null 2>&1 || true
    docker run -d --name wfai-pg --network "$NET" -e POSTGRES_PASSWORD=pw -p 55433:5432 \
      postgres:16.6-alpine -c max_connections=400 >/dev/null
  fi
  for _ in $(seq 1 30); do docker exec wfai-pg pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done
  # A role with a realistic password: secrets under 8 characters are not redacted (sanitize/redact.go), so a
  # password like "pw" would make the leak tests fail for the wrong reason.
  # Idempotent and safe when several worktrees start at once (a duplicate CREATE ROLE is swallowed).
  docker exec wfai-pg psql -U postgres -qc "DO \$\$BEGIN CREATE ROLE wfai_test LOGIN SUPERUSER PASSWORD 'wfai-test-Secret-4821'; EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL; END\$\$" >/dev/null
}

gorun() {
  docker run --rm --network "$NET" -v "$ROOT":/src -w /src/backend \
    -v wfai-gomod:/go/pkg/mod -v wfai-gocache:/root/.cache/go-build \
    -e TEST_DATABASE_URL="${TEST_DATABASE_URL:-}" -e GOFLAGS="${GOFLAGS:-}" "$GO_IMG" "$@"
}

case "$cmd" in
  pg-up) pg_up ;;
  go)
    pkgs="${*:-./...}"
    gorun bash -c "go vet $pkgs && go test $pkgs" ;;
  gopg)
    pg_up
    db="t_${KEY}_$(date +%s)_$$"
    docker exec wfai-pg psql -U postgres -qc "CREATE DATABASE $db" >/dev/null
    TEST_DATABASE_URL="postgres://wfai_test:wfai-test-Secret-4821@wfai-pg:5432/$db?sslmode=disable" \
      gorun go test -p 1 -timeout 90m "${@:-./...}"
    rc=$?
    docker exec wfai-pg psql -U postgres -qc "DROP DATABASE IF EXISTS $db WITH (FORCE)" >/dev/null || true
    exit $rc ;;
  gorun) gorun "$@" ;;
  py)
    docker run --rm -v "$ROOT":/repo -w /repo/agent-runtime -v "wfai-pyvenv-$KEY":/venv "$PY_IMG" bash -c \
      "set -e; [ -x /venv/bin/python ] || python -m venv /venv; \
       /venv/bin/pip install -q -r requirements-dev.txt -c constraints.txt; /venv/bin/python -m pytest -q $*" ;;
  fe|ferun)
    inner="npm run test:unit && npm run check:i18n && npx tsc --noEmit -p . && npx eslint src"
    [ "$cmd" = ferun ] && inner="$*"
    docker run --rm -v "$ROOT":/repo -w /repo/frontend -v "wfai-nm-$KEY":/repo/frontend/node_modules "$NODE_IMG" bash -c \
      "set -e; [ -f node_modules/.ok ] && cmp -s package-lock.json node_modules/.ok || { npm ci --no-audit --no-fund >/dev/null && cp package-lock.json node_modules/.ok; }; $inner" ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
