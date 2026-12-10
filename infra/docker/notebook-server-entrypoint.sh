#!/bin/sh
# Start the user's notebook server on :8888. Everything comes from the environment the
# platform sets; the process never gets the user's API key (it reads credentials.json).
set -eu

BASE="${JUPYTER_BASE_URL:-/}"
case "$BASE" in
  /*) ;;
  *) echo "JUPYTER_BASE_URL must start with /" >&2; exit 2 ;;
esac
case "$BASE" in */) ;; *) BASE="$BASE/" ;; esac
PORT="${NOTEBOOK_PORT:-8888}"
ROOT="${HOME:-/home/jovyan}"
mkdir -p "$ROOT/.config/mymlflow" "$ROOT/work"
chmod 700 "$ROOT/.config/mymlflow" 2>/dev/null || true

if [ "${NB_FLAVOR:-jupyterlab}" = "code-server" ]; then
  command -v code-server >/dev/null 2>&1 || { echo "this image was built without code-server (INSTALL_CODE_SERVER=1)" >&2; exit 2; }
  # The platform proxy already authenticates (ticket + cookie); the token keeps direct access closed.
  export PASSWORD="${JUPYTER_TOKEN:-}"
  exec code-server --bind-addr "0.0.0.0:${PORT}" --auth none --disable-telemetry \
    --abs-proxy-base-path "${BASE%/}" "$ROOT"
fi

# Origins allowed to open the WebSocket: the notebook origin (set by the platform).
ORIGIN_PAT="${JUPYTER_ALLOW_ORIGIN_PAT:-}"
if [ -n "$ORIGIN_PAT" ]; then
  set -- "--ServerApp.allow_origin_pat=$ORIGIN_PAT" "$@"
fi

exec jupyter lab \
  --ServerApp.base_url="$BASE" \
  --ServerApp.token="${JUPYTER_TOKEN:-}" \
  --ServerApp.ip=0.0.0.0 \
  --ServerApp.port="$PORT" \
  --ServerApp.root_dir="$ROOT" \
  --ServerApp.trust_xheaders=True \
  --ServerApp.terminals_enabled=True \
  --ServerApp.password="" \
  --no-browser \
  "$@"
