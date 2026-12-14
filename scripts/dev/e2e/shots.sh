#!/usr/bin/env bash
# Runs shots.mjs (documentation screenshots, es + en, WebP) in the Playwright image against the running stack.
# Usage: shots.sh [script.mjs]   env: OUT (default ~/Documents/angel/office-shots), ONLY=id1,id2 LOCALES=es,en
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
OUT="${OUT:-$HOME/Documents/angel/office-shots}"; mkdir -p "$OUT"
SCRIPT="${1:-shots.mjs}"
docker run --rm --network wfai-test --ipc=host -v "$ROOT/scripts/dev/e2e":/e2e:ro -v "$OUT":/out -w /tmp/t \
  -e ONLY="${ONLY:-}" -e LOCALES="${LOCALES:-es,en}" -e OUT=/out mcr.microsoft.com/playwright:v1.49.0-jammy bash -c \
  "npm init -y >/dev/null && npm i -s playwright@1.49.0 sharp >/dev/null && cp /e2e/*.mjs . && node $SCRIPT"
