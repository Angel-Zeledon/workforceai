#!/usr/bin/env bash
# mlflowctl - day-two operations for an mlflow install.
# Installed as <install dir>/mlflowctl by install.sh (and linked into
# /usr/local/bin when installed as root).
set -euo pipefail

CTL_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
INSTALL_DIR="$CTL_DIR"
# shellcheck source=lib.sh
. "$CTL_DIR/lib.sh"

ctl_usage() {
  cat <<'USAGE'
Usage: mlflowctl <command> [options]

  status                         versions, container health, readiness
  logs [service] [--no-follow]   service: api worker web caddy postgres redis migrate
  restart [service]              restart one service or all
  upgrade --version X [--registry R]   back up, pull X, migrate, restart
  upgrade --from-bundle FILE           same, from an offline bundle
  backup [--keep N] [--include-env] [--out DIR]
                                 database + artifacts into one .tar (default keep 7)
  restore FILE [--yes]           replace the data with a backup (asks first)
  config edit|validate|apply     optional advanced settings in config.env
  uninstall [--purge] [--yes]    stop and remove containers; --purge also deletes data
USAGE
}

require_stack_files() {
  [ -f "$INSTALL_DIR/.env" ] || die "$INSTALL_DIR/.env not found; is mlflow installed here?"
  docker info >/dev/null 2>&1 || die "cannot talk to Docker; run with sudo"
}

cmd_status() {
  require_stack_files
  echo "Install dir: $INSTALL_DIR"
  echo "Version:     $(env_get "$INSTALL_DIR/.env" MLFLOW_VERSION)"
  echo "URL:         https://$(env_get "$INSTALL_DIR/.env" MLFLOW_DOMAIN)"
  echo
  dc ps
  echo
  if wait_ready 6; then echo "Application: ready"; else echo "Application: NOT ready (see: mlflowctl logs api)"; return 1; fi
}

cmd_logs() {
  require_stack_files
  local follow=-f svc=()
  while [ $# -gt 0 ]; do
    case $1 in
      --no-follow) follow="";;
      *) svc+=("$1");;
    esac
    shift
  done
  # shellcheck disable=SC2086
  dc logs $follow --tail=200 "${svc[@]}"
}

cmd_restart() {
  require_stack_files
  dc restart "$@"
}

# ---- backup / restore ------------------------------------------------------

cmd_backup() {
  require_stack_files
  local keep=${MLFLOW_BACKUP_KEEP:-$MLFLOW_BACKUP_KEEP_DEFAULT} include_env=0 out="$INSTALL_DIR/backups"
  while [ $# -gt 0 ]; do
    case $1 in
      --keep) keep=${2:?--keep needs a number}; shift;;
      --include-env) include_env=1;;
      --out) out=${2:?--out needs a directory}; shift;;
      *) die "unknown backup option: $1";;
    esac
    shift
  done
  [[ $keep =~ ^[0-9]+$ ]] && [ "$keep" -ge 1 ] || die "--keep must be a positive number"
  mkdir -p "$out"
  chmod 700 "$out"
  local ts tmp final
  ts=$(date -u +%Y%m%d-%H%M%S)
  final="$out/mlflow-backup-$ts.tar"
  tmp=$(umask 077; mktemp -d "$out/.work.XXXXXX")
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp'" EXIT

  log "dumping the database"
  dc exec -T postgres pg_dump -U mlflow -d mlflow -Fc >"$tmp/db.dump"
  [ -s "$tmp/db.dump" ] || die "database dump is empty"
  log "archiving artifacts"
  dc exec -T api tar -czf - -C /data/artifacts . >"$tmp/artifacts.tgz"
  printf 'version=%s\ncreated=%s\n' "$(env_get "$INSTALL_DIR/.env" MLFLOW_VERSION)" "$ts" >"$tmp/backup.info"
  local files=(db.dump artifacts.tgz backup.info)
  if [ "$include_env" = 1 ]; then
    cp "$INSTALL_DIR/.env" "$tmp/env.backup"
    files+=(env.backup)
    warn "this backup contains your secrets; store it as carefully as .env"
  fi
  (umask 077; tar -cf "$final.part" -C "$tmp" "${files[@]}")
  mv "$final.part" "$final"
  chmod 600 "$final"
  log "backup written: $final ($(du -h "$final" | cut -f1))"

  # Retention: keep the newest N, by name (timestamps sort lexically).
  local old
  old=$(find "$out" -maxdepth 1 -name 'mlflow-backup-*.tar' | sort | head -n "-$keep" || true)
  if [ -n "$old" ]; then
    echo "$old" | while IFS= read -r f; do rm -f -- "$f"; done
    log "removed $(echo "$old" | wc -l | tr -d ' ') old backup(s); keeping $keep"
  fi
  [ "$include_env" = 1 ] || log "reminder: .env (encryption key) is NOT in this file; copy it separately"
}

cmd_restore() {
  require_stack_files
  local file="" ASSUME_YES=0
  while [ $# -gt 0 ]; do
    case $1 in
      --yes) ASSUME_YES=1;;
      -*) die "unknown restore option: $1";;
      *) file=$1;;
    esac
    shift
  done
  [ -f "$file" ] || die "usage: mlflowctl restore <backup.tar> [--yes]"
  local tmp
  tmp=$(umask 077; mktemp -d)
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp'" EXIT
  tar -xf "$file" -C "$tmp" db.dump artifacts.tgz backup.info 2>/dev/null || die "$file is not a valid mlflow backup"
  warn "restoring REPLACES the current database and artifacts with the contents of $(basename "$file") ($(grep '^created=' "$tmp/backup.info" | cut -d= -f2))."
  confirm "Continue?" || die "aborted"

  log "taking a safety backup of the current state first"
  cmd_backup --keep 30
  # cmd_backup installed its own EXIT trap; put ours back.
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp'" EXIT
  log "stopping the application"
  dc stop web api worker >/dev/null
  dc up -d postgres redis >/dev/null
  log "restoring the database"
  dc exec -T postgres pg_restore -U mlflow -d mlflow --clean --if-exists --no-owner <"$tmp/db.dump"
  log "restoring artifacts"
  dc run --rm --no-deps -T --entrypoint sh api -c 'find /data/artifacts -mindepth 1 -delete && tar -xzf - -C /data/artifacts' <"$tmp/artifacts.tgz"
  log "starting the application"
  dc up -d >/dev/null
  wait_ready 180 || die "application not ready after restore; check: mlflowctl logs"
  log "restore complete"
}

# ---- upgrade ---------------------------------------------------------------

cmd_upgrade() {
  require_stack_files
  local version="" registry="" bundle=""
  while [ $# -gt 0 ]; do
    case $1 in
      --version) version=${2:?--version needs a value}; shift;;
      --registry) registry=${2:?--registry needs a value}; shift;;
      --from-bundle) bundle=${2:?--from-bundle needs a path}; shift;;
      *) die "unknown upgrade option: $1";;
    esac
    shift
  done
  [ -n "$version" ] || [ -n "$bundle" ] || die "give --version X or --from-bundle FILE"
  local prev prev_registry
  prev=$(env_get "$INSTALL_DIR/.env" MLFLOW_VERSION)
  prev_registry=$(env_get "$INSTALL_DIR/.env" MLFLOW_REGISTRY)

  local BUNDLE_DIR="" BUNDLE_TMP="" BUNDLE_VERSION="" BUNDLE_ARCH=""
  # shellcheck disable=SC2064
  trap '[ -z "$BUNDLE_TMP" ] || rm -rf "$BUNDLE_TMP"' EXIT
  if [ -n "$bundle" ]; then
    prepare_bundle "$bundle"
    [ "$BUNDLE_ARCH" = "$(host_arch)" ] || die "bundle is for $BUNDLE_ARCH, this server is $(host_arch)"
    version=$BUNDLE_VERSION
    registry=$MLFLOW_BUNDLE_NAMESPACE
  else
    is_valid_version "$version" || die "invalid version: $version"
    [ -z "$registry" ] || is_valid_registry "$registry" || die "invalid registry: $registry"
    [ -n "$registry" ] || registry=$prev_registry
  fi
  [ "$version" != "$prev" ] || [ -n "$bundle" ] || die "already on version $version"

  log "upgrading $prev -> $version; taking a backup first"
  cmd_backup

  if [ -n "$bundle" ]; then
    log "loading images from the bundle"
    docker load -i "$BUNDLE_DIR/images.tar" >&2
    if [ -d "$BUNDLE_DIR/templates" ]; then
      install -m 644 "$BUNDLE_DIR/templates/docker-compose.yml" "$INSTALL_DIR/docker-compose.yml"
      install -m 644 "$BUNDLE_DIR/templates/Caddyfile" "$INSTALL_DIR/Caddyfile"
      [ ! -f "$BUNDLE_DIR/templates/config.env.template" ] || install -m 644 "$BUNDLE_DIR/templates/config.env.template" "$INSTALL_DIR/config.env.template"
    fi
  fi

  env_set "$INSTALL_DIR/.env" MLFLOW_PREVIOUS_VERSION "$prev"
  env_set "$INSTALL_DIR/.env" MLFLOW_PREVIOUS_REGISTRY "$prev_registry"
  env_set "$INSTALL_DIR/.env" MLFLOW_VERSION "$version"
  env_set "$INSTALL_DIR/.env" MLFLOW_REGISTRY "$registry"
  # config.env is never replaced by an upgrade; make sure one exists.
  [ ! -f "$INSTALL_DIR/config.env.template" ] || config_write_default "$INSTALL_DIR/config.env.template" "$INSTALL_DIR/config.env"
  dc config -q || die "configuration invalid after upgrade; .env still names the previous values in MLFLOW_PREVIOUS_*"

  if [ -z "$bundle" ]; then
    log "pulling images"
    dc pull --quiet >&2 || { upgrade_rollback_env "$prev" "$prev_registry"; die "pull failed; nothing was changed. Registry login needed? docker login ${registry%%/*}"; }
  fi

  log "running database migrations"
  dc up -d postgres redis >&2
  if ! dc run --rm migrate >&2; then
    upgrade_rollback_env "$prev" "$prev_registry"
    die "migration failed. The previous version is still configured; data is unchanged unless the migration partly applied. To be safe restore the backup just taken: mlflowctl restore <newest file in $INSTALL_DIR/backups>"
  fi
  log "restarting services"
  dc up -d >&2
  if wait_ready 300; then
    log "upgrade complete: now on $version (rollback: restore the backup taken above and set MLFLOW_VERSION=$prev)"
  else
    dc logs --tail=60 api >&2 || true
    die "the new version did not become ready. Roll back: mlflowctl restore <newest backup in $INSTALL_DIR/backups>, then upgrade --version $prev"
  fi
}

upgrade_rollback_env() {
  env_set "$INSTALL_DIR/.env" MLFLOW_VERSION "$1"
  env_set "$INSTALL_DIR/.env" MLFLOW_REGISTRY "$2"
}

# ---- optional advanced config ----------------------------------------------

config_files() {
  CONFIG_FILE="$INSTALL_DIR/config.env"
  CONFIG_TEMPLATE="$INSTALL_DIR/config.env.template"
  [ -f "$CONFIG_TEMPLATE" ] || die "$CONFIG_TEMPLATE not found; re-run the installer package for this version"
  config_write_default "$CONFIG_TEMPLATE" "$CONFIG_FILE"
}

cmd_config() {
  local sub=${1:-}
  [ $# -eq 0 ] || shift
  case $sub in
    edit)
      require_stack_files
      config_files
      "${EDITOR:-${VISUAL:-vi}}" "$CONFIG_FILE"
      chmod 600 "$CONFIG_FILE"
      if config_validate "$CONFIG_FILE" "$CONFIG_TEMPLATE"; then
        log "saved. Apply the changes with: mlflowctl config apply"
      else
        warn "fix the errors above, then run: mlflowctl config apply"
      fi
      ;;
    validate)
      config_files
      config_validate "$CONFIG_FILE" "$CONFIG_TEMPLATE" || die "config.env has errors"
      ;;
    apply)
      require_stack_files
      config_files
      config_validate "$CONFIG_FILE" "$CONFIG_TEMPLATE" || die "config.env has errors; nothing was changed"
      dc config -q || die "the resulting configuration is invalid; nothing was changed"
      log "recreating api and worker with the new settings"
      dc up -d --force-recreate api worker >&2
      wait_ready 180 || die "the application is not ready after applying; check: mlflowctl logs api"
      log "applied"
      ;;
    *) die "usage: mlflowctl config edit|validate|apply";;
  esac
}

# ---- uninstall -------------------------------------------------------------

cmd_uninstall() {
  require_stack_files
  local purge=0 ASSUME_YES=0
  while [ $# -gt 0 ]; do
    case $1 in
      --purge) purge=1;;
      --yes) ASSUME_YES=1;;
      *) die "unknown uninstall option: $1";;
    esac
    shift
  done
  if [ "$purge" = 1 ]; then
    warn "--purge DELETES the database, all artifacts, certificates and $INSTALL_DIR (including .env and backups). This cannot be undone."
    confirm "Delete everything?" || die "aborted"
    dc down -v --remove-orphans
    rm -f /usr/local/bin/mlflowctl
    log "all data removed; deleting $INSTALL_DIR"
    cd /
    rm -rf -- "$INSTALL_DIR"
  else
    warn "this stops and removes the containers. Data volumes, .env and backups are kept."
    confirm "Uninstall?" || die "aborted"
    dc down --remove-orphans
    rm -f /usr/local/bin/mlflowctl
    log "containers removed. Data is kept in Docker volumes and in $INSTALL_DIR; reinstall with install.sh, or remove it all with: mlflowctl uninstall --purge"
  fi
}

main() {
  local cmd=${1:-}
  [ $# -eq 0 ] || shift
  case $cmd in
    status) cmd_status "$@";;
    logs) cmd_logs "$@";;
    restart) cmd_restart "$@";;
    upgrade) cmd_upgrade "$@";;
    backup) cmd_backup "$@";;
    restore) cmd_restore "$@";;
    config) cmd_config "$@";;
    uninstall) cmd_uninstall "$@";;
    ""|-h|--help|help) ctl_usage;;
    *) ctl_usage >&2; die "unknown command: $cmd";;
  esac
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
