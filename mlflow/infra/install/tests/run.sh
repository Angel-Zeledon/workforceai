#!/usr/bin/env bash
# Plain-bash tests for the installer's pure functions. No Docker, no root.
# Runs on Linux and Git Bash:   bash infra/install/tests/run.sh
# shellcheck disable=SC2034,SC2016,SC2015
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
# shellcheck source=/dev/null
. "$ROOT/install.sh"
set +e   # test bodies assert explicitly

PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); }
fail() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1" >&2; }
check() { # check "name" command...
  local n=$1; shift
  if "$@" >/dev/null 2>&1; then ok; else fail "$n"; fi
}
check_not() {
  local n=$1; shift
  if "$@" >/dev/null 2>&1; then fail "$n"; else ok; fi
}
eq() { # eq "name" expected actual
  if [ "$2" = "$3" ]; then ok; else fail "$1: expected [$2] got [$3]"; fi
}
# dies "name" cmd... -> the command must exit non-zero (run in a subshell, as die exits)
dies() { local n=$1; shift; if ( "$@" ) >/dev/null 2>&1; then fail "$n (did not die)"; else ok; fi; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# ---- validation ----
check "domain ok" is_valid_domain mlflow.example.com
check "domain localhost" is_valid_domain localhost
check "domain ip" is_valid_domain 10.0.0.5
check_not "domain scheme" is_valid_domain https://x.com
check_not "domain space" is_valid_domain "a b.com"
check_not "domain empty" is_valid_domain ""
check_not "domain dash edge" is_valid_domain "-a.com"
check "email ok" is_valid_email a.b+c@ex-ample.co
check_not "email bad" is_valid_email "a@b"
check_not "email quote" is_valid_email 'a"b@ex.com'
check "version ok" is_valid_version 1.2.0-rc1
check_not "version bad" is_valid_version "1 2"
check_not "version slash" is_valid_version "a/b"
check "registry ok" is_valid_registry registry.example.com:5000/mlflow
check_not "registry upper" is_valid_registry "Bad/Reg"
check "version_ge eq" version_ge 2.20.0 2.20.0
check "version_ge gt" version_ge 2.29.1 2.20.0
check_not "version_ge lt" version_ge 2.3.0 2.20.0

# ---- arg parsing ----
parse_install_args --domain a.example.com --admin-email x@example.com --non-interactive --dir /srv/m --version 1.0 --from-bundle /tmp/b.tar.gz
eq "domain" a.example.com "$DOMAIN"
eq "admin email" x@example.com "$ADMIN_EMAIL"
eq "dir" /srv/m "$INSTALL_DIR"
eq "version" 1.0 "$VERSION"
eq "bundle" /tmp/b.tar.gz "$FROM_BUNDLE"
eq "non-interactive" 1 "$NON_INTERACTIVE"
parse_install_args --domain=b.example.com --email=t@example.com --registry=r.io/ns
eq "equals form" b.example.com "$DOMAIN"
eq "registry" r.io/ns "$REGISTRY"
eq "defaults reset" "" "$FROM_BUNDLE"
eq "default dir" /opt/mlflow "$INSTALL_DIR"
dies "unknown option" parse_install_args --nope
dies "missing value" parse_install_args --domain
dies "bundle+registry" parse_install_args --from-bundle x --registry y
dies "relative dir" parse_install_args --dir rel/path
dies "positional" parse_install_args stray

DOMAIN=; ADMIN_EMAIL=
dies "requires domain" validate_install_args
DOMAIN=a.example.com; ADMIN_EMAIL=bad
dies "bad admin email" validate_install_args
ADMIN_EMAIL=ok@example.com; ACME_EMAIL=; VERSION=; REGISTRY=; ADMIN_NAME=Admin; WORKSPACE_NAME=W
validate_install_args
eq "acme defaults to admin" ok@example.com "$ACME_EMAIL"
ADMIN_NAME='a"b'
dies "quote in name" validate_install_args

# ---- secrets ----
eq "hex length" 48 "$(gen_hex 24 | tr -d '\n' | wc -c | tr -d ' ')"
check "hex charset" bash -c '[[ $(openssl rand -hex 8) =~ ^[0-9a-f]+$ ]]'
k=$(gen_fernet_key)
eq "fernet length" 44 "${#k}"
check "fernet url-safe" bash -c '[[ "$1" =~ ^[A-Za-z0-9_-]{43}=$ ]]' _ "$k"
p=$(gen_password)
eq "password length" 24 "${#p}"
check "password alnum" bash -c '[[ "$1" =~ ^[A-Za-z0-9]+$ ]]' _ "$p"
[ "$(gen_password)" != "$(gen_password)" ] && ok || fail "passwords repeat"
[ "$(gen_fernet_key)" != "$(gen_fernet_key)" ] && ok || fail "fernet repeat"

# ---- env rendering ----
E="$TMP/.env"
DOMAIN=m.example.com; ACME_EMAIL=ops@example.com; ADMIN_EMAIL=adm@example.com; VERSION=1.0.0; REGISTRY=reg.io/ns
render_env "$E"
[ "$(uname -s)" = Linux ] && eq "env mode" 600 "$(stat -c %a "$E")"
eq "env version" 1.0.0 "$(env_get "$E" MLFLOW_VERSION)"
eq "env domain" m.example.com "$(env_get "$E" MLFLOW_DOMAIN)"
eq "env smtp port" 587 "$(env_get "$E" MLFLOW_SMTP_PORT)"
pgv=$(env_get "$E" MLFLOW_PG_PASSWORD); eq "env pg len" 48 "${#pgv}"
eq "env jwt len" 64 "$(env_get "$E" MLFLOW_JWT_SECRET | wc -c | tr -d ' ')"
eq "env key len" 44 "$(env_get "$E" MLFLOW_SECRETS_KEY | wc -c | tr -d ' ')"
pg1=$(env_get "$E" MLFLOW_PG_PASSWORD); key1=$(env_get "$E" MLFLOW_SECRETS_KEY)
# idempotent: secrets survive a re-render, other values update
VERSION=1.1.0; DOMAIN=n.example.com
render_env "$E"
eq "pg stable" "$pg1" "$(env_get "$E" MLFLOW_PG_PASSWORD)"
eq "key stable" "$key1" "$(env_get "$E" MLFLOW_SECRETS_KEY)"
eq "version updated" 1.1.0 "$(env_get "$E" MLFLOW_VERSION)"
eq "domain updated" n.example.com "$(env_get "$E" MLFLOW_DOMAIN)"
eq "no duplicate keys" 1 "$(grep -c '^MLFLOW_VERSION=' "$E")"
# user edit survives
env_set "$E" MLFLOW_SMTP_HOST smtp.example.com
render_env "$E"
eq "smtp kept" smtp.example.com "$(env_get "$E" MLFLOW_SMTP_HOST)"
dies "multiline value" env_set "$E" X $'a\nb'
# value with = and special chars round-trips
env_set "$E" MLFLOW_SMTP_PASSWORD 'p=a$s#w'
eq "special value" 'p=a$s#w' "$(env_get "$E" MLFLOW_SMTP_PASSWORD)"

# ---- optional advanced config (config.env) ----
TPL="$ROOT/templates/config.env.template"
keys=$(config_known_keys "$TPL")
check "template lists smtp host" bash -c 'printf "%s
" "$1" | grep -qx MLFLOW_SMTP_HOST' _ "$keys"
check "template lists s3 bucket" bash -c 'printf "%s
" "$1" | grep -qx MLFLOW_STORAGE_BUCKET' _ "$keys"
check_not "template has no PYCARET_" grep -q PYCARET_ "$TPL"
check_not "template has no active setting" grep -qE '^[A-Z]' "$TPL"
CF="$TMP/config.env"
config_write_default "$TPL" "$CF"
check "config created" test -f "$CF"
[ "$(uname -s)" = Linux ] && eq "config mode" 600 "$(stat -c %a "$CF")"
check "pristine template validates" config_validate "$CF" "$TPL"
echo 'MLFLOW_SMTP_HOST=mine' >>"$CF"
config_write_default "$TPL" "$CF"
check "config not overwritten" grep -q '^MLFLOW_SMTP_HOST=mine' "$CF"
check "valid values pass" bash -c '. "$1/lib.sh"; printf "MLFLOW_SMTP_PORT=2525
MLFLOW_ALLOW_PRIVATE_EGRESS=true
MLFLOW_CORS_ORIGINS=[\"https://a.example.com\"]
MLFLOW_PUBLIC_BASE_URL=https://x.example.com
" >"$2"; config_validate "$2" "$3"' _ "$ROOT" "$TMP/ok.env" "$TPL"
printf 'MLFLOW_SMTP_PORT=abc
' >"$TMP/bad1.env"
check_not "int type error" config_validate "$TMP/bad1.env" "$TPL"
printf 'MLFLOW_ALLOW_PUBLIC_SIGNUP=maybe
' >"$TMP/bad2.env"
check_not "bool type error" config_validate "$TMP/bad2.env" "$TPL"
printf 'MLFLOW_PUBLIC_BASE_URL=example.com
' >"$TMP/bad3.env"
check_not "url type error" config_validate "$TMP/bad3.env" "$TPL"
printf 'MLFLOW_CORS_ORIGINS=https://a
' >"$TMP/bad4.env"
check_not "json type error" config_validate "$TMP/bad4.env" "$TPL"
printf 'just words
' >"$TMP/bad5.env"
check_not "malformed line" config_validate "$TMP/bad5.env" "$TPL"
printf 'MLFLOW_SMTP_HOSTT=x
' >"$TMP/unk.env"
check "unknown key is only a warning" config_validate "$TMP/unk.env" "$TPL"
config_validate "$TMP/unk.env" "$TPL" 2>"$TMP/unk.err"
check "did-you-mean" grep -q 'did you mean MLFLOW_SMTP_HOST' "$TMP/unk.err"
printf 'MLFLOW_JWT_SECRET=x
' >"$TMP/mgd.env"
config_validate "$TMP/mgd.env" "$TPL" 2>"$TMP/mgd.err"
check "managed key warned" grep -q 'managed by the installer' "$TMP/mgd.err"
printf 'PYCARET_SMTP_PORT=abc
' >"$TMP/legacy.env"
check_not "legacy PYCARET_ name still type-checked" config_validate "$TMP/legacy.env" "$TPL"

# ---- compose validation (only when docker compose is available) ----
if docker compose version >/dev/null 2>&1; then
  C="$TMP/c"; mkdir -p "$C"
  cp "$ROOT/templates/docker-compose.yml" "$ROOT/templates/Caddyfile" "$C/"
  cp "$E" "$C/.env"
  # config.env is optional: the first check runs without it, the second with it
  if docker compose --project-directory "$C" -f "$C/docker-compose.yml" --env-file "$C/.env" config -q 2>"$TMP/cfg.err"; then ok; else fail "compose config: $(cat "$TMP/cfg.err")"; fi
  cp "$TPL" "$C/config.env"
  if docker compose --project-directory "$C" -f "$C/docker-compose.yml" --env-file "$C/.env" config -q 2>"$TMP/cfg2.err"; then ok; else fail "compose config with config.env: $(cat "$TMP/cfg2.err")"; fi
  rm -f "$C/config.env"
  # a missing secret must be refused
  grep -v '^MLFLOW_JWT_SECRET=' "$E" >"$C/.env.nojwt"
  if docker compose --project-directory "$C" -f "$C/docker-compose.yml" --env-file "$C/.env.nojwt" config -q 2>/dev/null; then fail "compose accepted missing JWT secret"; else ok; fi
else
  echo "note: docker compose not available; compose validation skipped" >&2
fi

printf '%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
