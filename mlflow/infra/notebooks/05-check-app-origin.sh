#!/bin/sh
# Refuse to start without exactly one app origin: it lands in the CSP
# (frame-ancestors) and in /bridge/config.js, so it must be a plain origin.
set -e
# grep matches line by line: a value with a second line (or a CR) must not pass
# on its first line. printf adds no newline, so any newline counted is inside the value.
if [ "$(printf '%s' "${APP_ORIGIN:-}" | wc -l)" -ne 0 ] || printf '%s' "${APP_ORIGIN:-}" | grep -q "$(printf '\r')"; then
  echo "APP_ORIGIN must be a single line" >&2
  exit 1
fi
if ! printf '%s' "${APP_ORIGIN:-}" | grep -Eq '^https?://[A-Za-z0-9.-]+(:[0-9]+)?$'; then
  echo "APP_ORIGIN must be an origin like https://app.example.com (got: '${APP_ORIGIN:-}')" >&2
  exit 1
fi

# Optional: the API origin browser notebooks may call (lands in connect-src).
# Empty means none; otherwise it must be a plain origin on one line.
if [ -n "${NOTEBOOK_API_ORIGIN:-}" ]; then
  if [ "$(printf '%s' "${NOTEBOOK_API_ORIGIN}" | wc -l)" -ne 0 ] || printf '%s' "${NOTEBOOK_API_ORIGIN}" | grep -q "$(printf '\r')"; then
    echo "NOTEBOOK_API_ORIGIN must be a single line" >&2
    exit 1
  fi
  if ! printf '%s' "${NOTEBOOK_API_ORIGIN}" | grep -Eq '^https?://[A-Za-z0-9.-]+(:[0-9]+)?$'; then
    echo "NOTEBOOK_API_ORIGIN must be an origin like https://api.example.com (got: '${NOTEBOOK_API_ORIGIN}')" >&2
    exit 1
  fi
fi
