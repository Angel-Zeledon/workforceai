#!/bin/sh
# PyCaret API container entrypoint.
#
# Responsibilities:
#   1. Make PYCARET_SECRETS_KEY deterministic across restarts.
#      - If the user supplied one via env, use it.
#      - Else, generate one on first run, persist to /data/.secrets/fernet.key,
#        and reuse it on every subsequent start.
#      Without this step the api auto-rotates an ephemeral key each restart,
#      which silently breaks every previously-encrypted secret in the DB
#      (we lived this bug in session 55 — don't repeat it).
#   2. Same for PYCARET_JWT_SECRET (persisted to /data/.secrets/jwt.secret),
#      so a quick-start install never signs tokens with a key that is
#      printed in the public repo (security audit AU-2).
#   3. Exec the actual server. (Replace this process so docker stop signals
#      reach uvicorn directly — no "leaked PID 1" weirdness.)

set -eu

# `docker run <image> agent`: a compute agent (bring-your-own compute). It
# only talks outbound to the API and needs none of the server secrets below.
if [ "${1:-}" = "agent" ]; then
    shift
    exec pycaret-server agent "$@"
fi

# More than one API replica (Kubernetes): a key generated into a pod-local
# /data would differ per pod and make tokens and stored secrets unreadable by the
# others. Set PYCARET_REQUIRE_EXTERNAL_SECRETS=1 there to refuse to start
# instead of generating.
case "${PYCARET_REQUIRE_EXTERNAL_SECRETS:-}" in
    1|true|TRUE|yes)
        if [ -z "${PYCARET_SECRETS_KEY:-}" ] || [ -z "${PYCARET_JWT_SECRET:-}" ]; then
            echo "[entrypoint] PYCARET_REQUIRE_EXTERNAL_SECRETS is set: PYCARET_SECRETS_KEY and PYCARET_JWT_SECRET must come from the environment (one value shared by every replica)" >&2
            exit 1
        fi
        ;;
esac

SECRETS_DIR="/data/.secrets"
KEY_FILE="$SECRETS_DIR/fernet.key"

if [ -z "${PYCARET_SECRETS_KEY:-}" ]; then
    if [ ! -f "$KEY_FILE" ]; then
        mkdir -p "$SECRETS_DIR"
        # Generate a Fernet key (base64-urlsafe 32 bytes). We use python's
        # cryptography (already a runtime dep — it powers crypto.py).
        python -c "from cryptography.fernet import Fernet; import sys; sys.stdout.write(Fernet.generate_key().decode())" > "$KEY_FILE"
        chmod 600 "$KEY_FILE"
        echo "[entrypoint] generated new PYCARET_SECRETS_KEY → $KEY_FILE (0600)"
    fi
    PYCARET_SECRETS_KEY="$(cat "$KEY_FILE")"
    export PYCARET_SECRETS_KEY
    echo "[entrypoint] using persisted PYCARET_SECRETS_KEY from $KEY_FILE"
else
    echo "[entrypoint] using PYCARET_SECRETS_KEY from environment"
fi

JWT_FILE="$SECRETS_DIR/jwt.secret"

if [ -z "${PYCARET_JWT_SECRET:-}" ]; then
    if [ ! -f "$JWT_FILE" ]; then
        mkdir -p "$SECRETS_DIR"
        python -c "import secrets, sys; sys.stdout.write(secrets.token_hex(32))" > "$JWT_FILE"
        chmod 600 "$JWT_FILE"
        echo "[entrypoint] generated new PYCARET_JWT_SECRET → $JWT_FILE (0600)"
    fi
    PYCARET_JWT_SECRET="$(cat "$JWT_FILE")"
    export PYCARET_JWT_SECRET
    echo "[entrypoint] using persisted PYCARET_JWT_SECRET from $JWT_FILE"
else
    echo "[entrypoint] using PYCARET_JWT_SECRET from environment"
fi

exec "$@"
