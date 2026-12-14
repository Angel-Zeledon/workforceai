#!/usr/bin/env bash
# Runs tour.mjs in the official Playwright image against the running stack (stack.sh up).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
OUTDIR="$ROOT/scripts/dev/e2e/out"; rm -rf "$OUTDIR"; mkdir -p "$OUTDIR"
docker run --rm --network wfai-test --ipc=host -v "$ROOT/scripts/dev/e2e":/e2e:ro -v "$OUTDIR":/out -w /tmp/t \
  -e ROUTES="${ROUTES:-}" mcr.microsoft.com/playwright:v1.49.0-jammy bash -c \
  "npm init -y >/dev/null && npm i -s playwright@1.49.0 >/dev/null && cp /e2e/tour.mjs . && node tour.mjs"
