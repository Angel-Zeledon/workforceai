#!/usr/bin/env bash
# mlflow - one-command installer for a fresh Linux server with Docker.
#
#   sudo ./install.sh --domain mlflow.example.com --admin-email you@example.com
#
# Idempotent: re-running keeps existing secrets and data, refreshes the
# compose files, and only creates the admin account if none exists.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$SCRIPT_DIR/lib.sh"

usage() {
  cat <<USAGE
Usage: install.sh [options]

  --domain HOST         public host name of this server (DNS must point here)
  --email ADDR          contact address for the TLS certificate (default: admin email)
  --admin-email ADDR    email of the first administrator account
  --admin-name NAME     display name of that account (default: Administrator)
  --workspace NAME      name of the first workspace (default: Default)
  --dir PATH            install directory (default: $MLFLOW_DEFAULT_DIR)
  --version TAG         release to install (default: VERSION file, else "latest")
  --registry HOST/NS    image registry namespace (default: $MLFLOW_DEFAULT_REGISTRY)
  --from-bundle PATH    install from an offline bundle (.tar.gz or extracted dir)
  --non-interactive     never prompt; fail when a required value is missing
  --skip-checks         skip the RAM / disk / port checks
  --force               allow changing the version of an existing install
  -h, --help            show this help

Environment: MLFLOW_ADMIN_PASSWORD sets the admin password instead of
generating one (it is then not printed).
USAGE
}

# parse_install_args "$@" -> sets DOMAIN ACME_EMAIL ADMIN_EMAIL ... globals.
parse_install_args() {
  DOMAIN=""; ACME_EMAIL=""; ADMIN_EMAIL=""; ADMIN_NAME="Administrator"
  WORKSPACE_NAME="Default"; INSTALL_DIR="$MLFLOW_DEFAULT_DIR"; VERSION=""
  REGISTRY=""; FROM_BUNDLE=""; NON_INTERACTIVE=0; SKIP_CHECKS=0; FORCE=0
  local a v
  while [ $# -gt 0 ]; do
    a=$1
    case $a in
      --*=*) v=${a#*=}; a=${a%%=*}; shift;;
      -h|--help) usage; exit 0;;
      --non-interactive|--skip-checks|--force) v=""; shift;;
      --*) [ $# -ge 2 ] || die "option $a needs a value"; v=$2; shift 2;;
      *) die "unexpected argument: $a (see --help)";;
    esac
    case $a in
      --domain) DOMAIN=$v;;
      --email) ACME_EMAIL=$v;;
      --admin-email) ADMIN_EMAIL=$v;;
      --admin-name) ADMIN_NAME=$v;;
      --workspace) WORKSPACE_NAME=$v;;
      --dir) INSTALL_DIR=$v;;
      --version) VERSION=$v;;
      --registry) REGISTRY=$v;;
      --from-bundle) FROM_BUNDLE=$v;;
      --non-interactive) NON_INTERACTIVE=1;;
      --skip-checks) SKIP_CHECKS=1;;
      --force) FORCE=1;;
      *) die "unknown option: $a (see --help)";;
    esac
  done
  if [ -n "$FROM_BUNDLE" ] && [ -n "$REGISTRY" ]; then
    die "--from-bundle and --registry are mutually exclusive"
  fi
  case $INSTALL_DIR in /*) ;; *) die "--dir must be an absolute path";; esac
}

# validate_install_args -> dies on the first invalid value.
validate_install_args() {
  [ -n "$DOMAIN" ] || die "--domain is required"
  is_valid_domain "$DOMAIN" || die "invalid domain: $DOMAIN (host name only, no https://)"
  [ -n "$ADMIN_EMAIL" ] || die "--admin-email is required"
  is_valid_email "$ADMIN_EMAIL" || die "invalid admin email: $ADMIN_EMAIL"
  [ -n "$ACME_EMAIL" ] || ACME_EMAIL=$ADMIN_EMAIL
  is_valid_email "$ACME_EMAIL" || die "invalid --email: $ACME_EMAIL"
  [ -z "$VERSION" ] || is_valid_version "$VERSION" || die "invalid version: $VERSION"
  [ -z "$REGISTRY" ] || is_valid_registry "$REGISTRY" || die "invalid registry: $REGISTRY"
  case $ADMIN_NAME$WORKSPACE_NAME in
    *[\"\\]*|*$'\n'*) die "names must not contain quotes, backslashes or newlines";;
  esac
}

prompt_missing() {
  [ "$NON_INTERACTIVE" = 0 ] && [ -t 0 ] || return 0
  [ -n "$DOMAIN" ] || read -r -p "Public domain of this server (e.g. mlflow.example.com): " DOMAIN
  [ -n "$ADMIN_EMAIL" ] || read -r -p "Administrator email: " ADMIN_EMAIL
  if [ -z "$ACME_EMAIL" ]; then
    read -r -p "Email for TLS certificate notices [$ADMIN_EMAIL]: " ACME_EMAIL
  fi
}

# ---- prerequisites ---------------------------------------------------------

port_in_use() {
  local p=$1
  if command -v ss >/dev/null 2>&1; then
    ss -H -ltn "sport = :$p" 2>/dev/null | grep -q .
  elif command -v netstat >/dev/null 2>&1; then
    netstat -ltn 2>/dev/null | grep -q "[.:]$p "
  else
    (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null
  fi
}

stack_running() {
  [ -f "$INSTALL_DIR/docker-compose.yml" ] && [ -f "$INSTALL_DIR/.env" ] || return 1
  [ -n "$(dc ps -q caddy 2>/dev/null)" ]
}

check_prerequisites() {
  local arch ram_kib ram_mib avail_gib cv p disk_path
  [ "$(uname -s)" = Linux ] || die "the installer supports Linux servers only"
  arch=$(host_arch)
  case $arch in
    unsupported:*) die "unsupported CPU architecture: ${arch#unsupported:} (need x86_64 or aarch64)";;
  esac
  command -v docker >/dev/null 2>&1 || die "Docker is not installed. Install Docker Engine: https://docs.docker.com/engine/install/"
  docker info >/dev/null 2>&1 || die "cannot talk to the Docker daemon. Is it running, and are you root (or in the docker group)? Try: sudo ./install.sh ..."
  cv=$(docker compose version --short 2>/dev/null || true)
  [ -n "$cv" ] || die "the Docker Compose plugin is missing. Install docker-compose-plugin: https://docs.docker.com/compose/install/linux/"
  cv=${cv#v}
  version_ge "$cv" "$MLFLOW_MIN_COMPOSE" || die "Docker Compose $cv is too old; need $MLFLOW_MIN_COMPOSE or newer"
  command -v openssl >/dev/null 2>&1 || die "openssl is required (apt install openssl)"

  if [ -n "${BUNDLE_ARCH:-}" ] && [ "$BUNDLE_ARCH" != "$arch" ]; then
    die "this bundle is for $BUNDLE_ARCH but the server is $arch"
  fi

  if [ "$SKIP_CHECKS" = 1 ]; then
    warn "skipping RAM, disk and port checks (--skip-checks)"
    return 0
  fi

  ram_kib=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || echo 0)
  ram_mib=$((ram_kib / 1024))
  [ "$ram_mib" -ge "$MLFLOW_MIN_RAM_MIB" ] || die "only ${ram_mib} MiB RAM; need at least 4 GiB (8 GiB recommended)"
  [ "$ram_mib" -ge 7600 ] || warn "${ram_mib} MiB RAM is enough to start, but 8 GiB or more is recommended for model training"

  disk_path=/var/lib/docker
  [ -d "$disk_path" ] || disk_path=/
  avail_gib=$(df -Pk "$disk_path" | awk 'NR==2 {print int($4/1048576)}')
  [ "$avail_gib" -ge "$MLFLOW_MIN_DISK_GIB" ] || die "only ${avail_gib} GiB free under $disk_path; need at least ${MLFLOW_MIN_DISK_GIB} GiB"

  if ! stack_running; then
    for p in 80 443; do
      if port_in_use "$p"; then
        die "port $p is already in use. Stop the service using it (see: ss -ltnp 'sport = :$p'); mymlflow needs ports 80 and 443 for HTTPS."
      fi
    done
  fi

  if command -v getent >/dev/null 2>&1 && ! [[ $DOMAIN =~ ^[0-9.]+$ ]] && [ "$DOMAIN" != localhost ]; then
    getent hosts "$DOMAIN" >/dev/null 2>&1 || warn "$DOMAIN does not resolve yet. Create the DNS A/AAAA record pointing to this server, or the HTTPS certificate cannot be issued."
  fi
}

# ---- image source ----------------------------------------------------------

BUNDLE_DIR=""; BUNDLE_TMP=""; BUNDLE_VERSION=""; BUNDLE_ARCH=""; TEMPLATE_DIR=""
cleanup() { [ -z "$BUNDLE_TMP" ] || rm -rf "$BUNDLE_TMP"; }

resolve_source() {
  # The installer is being run from inside an extracted bundle.
  if [ -z "$FROM_BUNDLE" ] && [ -z "$REGISTRY" ] && [ -f "$SCRIPT_DIR/images.tar" ]; then
    FROM_BUNDLE=$SCRIPT_DIR
  fi
  if [ -n "$FROM_BUNDLE" ]; then
    prepare_bundle "$FROM_BUNDLE"
    if [ -n "$VERSION" ] && [ "$VERSION" != "$BUNDLE_VERSION" ]; then
      die "--version $VERSION does not match the bundle ($BUNDLE_VERSION)"
    fi
    VERSION=$BUNDLE_VERSION
    REGISTRY=$MLFLOW_BUNDLE_NAMESPACE
    TEMPLATE_DIR=$BUNDLE_DIR/templates
  else
    [ -n "$REGISTRY" ] || REGISTRY=$MLFLOW_DEFAULT_REGISTRY
    if [ -z "$VERSION" ] && [ -f "$SCRIPT_DIR/VERSION" ]; then
      VERSION=$(tr -d '[:space:]' <"$SCRIPT_DIR/VERSION")
    fi
    [ -n "$VERSION" ] || VERSION=latest
    is_valid_version "$VERSION" || die "invalid version: $VERSION"
    TEMPLATE_DIR=$SCRIPT_DIR/templates
  fi
  [ -f "$TEMPLATE_DIR/docker-compose.yml" ] || die "compose template missing in $TEMPLATE_DIR"
}

load_images() {
  if [ -n "$BUNDLE_DIR" ]; then
    log "loading images from the bundle (this takes a few minutes)"
    docker load -i "$BUNDLE_DIR/images.tar" >&2
  else
    log "pulling images from $REGISTRY"
    dc pull --quiet >&2 || die "could not pull images from $REGISTRY. If it needs credentials run: docker login ${REGISTRY%%/*}"
  fi
}

install_files() {
  mkdir -p "$INSTALL_DIR"
  chmod 750 "$INSTALL_DIR"
  install -m 644 "$TEMPLATE_DIR/docker-compose.yml" "$INSTALL_DIR/docker-compose.yml"
  install -m 644 "$TEMPLATE_DIR/Caddyfile" "$INSTALL_DIR/Caddyfile"
  install -m 644 "$TEMPLATE_DIR/config.env.template" "$INSTALL_DIR/config.env.template"
  # Optional advanced settings; created once, never overwritten (upgrades and
  # re-runs keep the operator's edits). May hold secrets, hence 0600.
  config_write_default "$INSTALL_DIR/config.env.template" "$INSTALL_DIR/config.env"
  install -m 644 "$SCRIPT_DIR/lib.sh" "$INSTALL_DIR/lib.sh"
  install -m 755 "$SCRIPT_DIR/mlflowctl.sh" "$INSTALL_DIR/mlflowctl"
  mkdir -p "$INSTALL_DIR/backups"
  chmod 700 "$INSTALL_DIR/backups"
  if [ "$(id -u)" = 0 ] && [ -d /usr/local/bin ]; then
    ln -sf "$INSTALL_DIR/mlflowctl" /usr/local/bin/mlflowctl
  fi
}

# ---- admin bootstrap -------------------------------------------------------

# Exit 0 = needs bootstrap, non-zero = already done (or not reachable).
needs_bootstrap() {
  dc exec -T api python -c "
import json, sys, urllib.request
d = json.load(urllib.request.urlopen('http://127.0.0.1:8020/api/v1/setup/status', timeout=10))
sys.exit(1 if d.get('is_bootstrapped') else 0)" >/dev/null 2>&1
}

# bootstrap_admin PASSWORD -> creates the first admin + workspace. The password
# travels over stdin only (never argv or environment) and is not logged.
bootstrap_admin() {
  local pw=$1
  printf '{"email":"%s","password":"%s","display_name":"%s","workspace_name":"%s"}' \
    "$ADMIN_EMAIL" "$pw" "$ADMIN_NAME" "$WORKSPACE_NAME" |
    dc exec -T api python -c "
import sys, urllib.error, urllib.request
req = urllib.request.Request('http://127.0.0.1:8020/api/v1/setup/bootstrap',
    data=sys.stdin.buffer.read(), headers={'Content-Type': 'application/json'}, method='POST')
try:
    urllib.request.urlopen(req, timeout=30)
except urllib.error.HTTPError as e:
    print('bootstrap failed: HTTP %s' % e.code, file=sys.stderr)
    sys.exit(3 if e.code == 409 else 1)
" >/dev/null
}

# The one-time password goes to the terminal (stdout) only; this script writes
# it to no file and no log.
print_summary() {
  local note=$1 generated=$2 pw=$3
  echo
  echo "================================================================"
  echo " mymlflow $VERSION is running"
  echo "================================================================"
  echo "  URL:       https://$DOMAIN"
  if [ "$note" = created ]; then
    echo "  Admin:     $ADMIN_EMAIL"
    if [ "$generated" = 1 ]; then
      echo "  Password:  $pw"
      echo
      echo "  This password is shown ONLY NOW and is stored nowhere."
      echo "  Sign in and change it right away."
    else
      echo "  Password:  (the one you supplied in MLFLOW_ADMIN_PASSWORD)"
    fi
  else
    echo "  Admin:     an administrator account already exists; nothing was changed."
  fi
  echo
  echo "Next steps"
  echo "  1. Open https://$DOMAIN and sign in. The first certificate can take"
  echo "     a minute; if the browser warns, check DNS and ports 80/443."
  echo "  2. Back up $INSTALL_DIR/.env somewhere safe: it holds the encryption key."
  echo "  3. Schedule backups (daily example, as root):"
  echo "       echo '30 3 * * * root $INSTALL_DIR/mlflowctl backup' > /etc/cron.d/mlflow-backup"
  echo "  4. Manage the install with: $INSTALL_DIR/mlflowctl status | logs | upgrade | backup"
  echo "  5. To send password-reset emails, set MLFLOW_SMTP_* in $INSTALL_DIR/.env,"
  echo "     then: $INSTALL_DIR/mlflowctl restart"
  echo
}

# ---- main ------------------------------------------------------------------

main() {
  parse_install_args "$@"
  trap cleanup EXIT
  prompt_missing
  validate_install_args
  require_openssl

  resolve_source
  check_prerequisites

  if [ -f "$INSTALL_DIR/.env" ]; then
    local old
    old=$(env_get "$INSTALL_DIR/.env" MLFLOW_VERSION)
    if [ -n "$old" ] && [ "$old" != "$VERSION" ] && [ "$FORCE" = 0 ]; then
      die "$INSTALL_DIR already runs version $old. To upgrade use: $INSTALL_DIR/mlflowctl upgrade --version $VERSION  (or add --force here)"
    fi
    log "existing installation found in $INSTALL_DIR; keeping its secrets and data"
  fi

  install_files
  render_env "$INSTALL_DIR/.env"
  dc config -q || die "the generated configuration is invalid"

  load_images
  log "starting services"
  dc up -d >&2 || { dc logs --tail=40 >&2 || true; die "services failed to start"; }

  log "waiting for the application (the first start runs database migrations)"
  if ! wait_ready 300; then
    dc ps >&2 || true
    dc logs --tail=60 migrate api >&2 || true
    die "the application did not become ready in 5 minutes; see the logs above, or run: $INSTALL_DIR/mlflowctl logs"
  fi

  local admin_pw="" generated=0 note=existing
  if needs_bootstrap; then
    if [ -n "${MLFLOW_ADMIN_PASSWORD:-}" ]; then
      admin_pw=$MLFLOW_ADMIN_PASSWORD
      [ "${#admin_pw}" -ge 8 ] || die "MLFLOW_ADMIN_PASSWORD must be at least 8 characters"
      case $admin_pw in
        *[\"\\]*|*$'\n'*) die "MLFLOW_ADMIN_PASSWORD must not contain quotes, backslashes or newlines";;
      esac
    else
      admin_pw=$(gen_password)
      generated=1
    fi
    bootstrap_admin "$admin_pw" || die "could not create the administrator account"
    note=created
  fi

  print_summary "$note" "$generated" "$admin_pw"
  admin_pw=""
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
