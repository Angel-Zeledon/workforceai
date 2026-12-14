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

# Optional SSH (VS Code Remote-SSH, `mymlflow ssh`): a non-root sshd on 2222, public keys only.
# The platform publishes the port on the host's loopback and relays it through the agent tunnel.
if [ -n "${MLFLOW_SSH_AUTHORIZED_KEYS_B64:-}" ]; then
  SSHD="$(command -v sshd || ls /usr/sbin/sshd 2>/dev/null || true)"
  if [ -z "$SSHD" ]; then
    echo "SSH was requested but this image has no sshd (build with INSTALL_SSHD=1)" >&2
  else
    SDIR="$ROOT/.ssh-server"
    mkdir -p "$SDIR" "$ROOT/.ssh"
    chmod 700 "$SDIR" "$ROOT/.ssh"
    [ -f "$SDIR/ssh_host_ed25519_key" ] || ssh-keygen -q -t ed25519 -N "" -f "$SDIR/ssh_host_ed25519_key"
    printf '%s' "$MLFLOW_SSH_AUTHORIZED_KEYS_B64" | base64 -d > "$ROOT/.ssh/authorized_keys"
    chmod 600 "$ROOT/.ssh/authorized_keys"
    unset MLFLOW_SSH_AUTHORIZED_KEYS_B64
    cat > "$SDIR/sshd_config" <<EOF
Port 2222
ListenAddress 0.0.0.0
HostKey $SDIR/ssh_host_ed25519_key
PidFile $SDIR/sshd.pid
AuthorizedKeysFile $ROOT/.ssh/authorized_keys
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
UsePAM no
AllowUsers jovyan
StrictModes no
AllowTcpForwarding yes
PermitUserEnvironment no
X11Forwarding no
ClientAliveInterval 30
ClientAliveCountMax 4
EOF
    "$SSHD" -f "$SDIR/sshd_config" -E "$SDIR/sshd.log" || echo "sshd did not start" >&2
  fi
fi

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
