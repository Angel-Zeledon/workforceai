#!/bin/sh
# Refuse to start without exactly one app origin: it lands in the CSP
# (frame-ancestors) and in /bridge/config.js, so it must be a plain origin.
set -e
if ! printf '%s' "${APP_ORIGIN:-}" | grep -Eq '^https?://[A-Za-z0-9.-]+(:[0-9]+)?$'; then
  echo "APP_ORIGIN must be an origin like https://app.example.com (got: '${APP_ORIGIN:-}')" >&2
  exit 1
fi
