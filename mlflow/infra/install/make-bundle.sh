#!/usr/bin/env bash
# Vendor-side: build the mlflow images for a git ref and pack them, with the
# installer, into one offline bundle for air-gapped customers.
#
#   infra/install/make-bundle.sh --ref v1.2.0 --version 1.2.0 [--arch amd64] [--out ./dist] [--push REGISTRY/NS]
#
# Output (in --out):
#   mlflow-<version>-<arch>.tar.gz   the bundle
#   SHA256SUMS                       checksum of the bundle (ship it alongside)
#
# Bundle layout: install.sh lib.sh mlflowctl.sh templates/ VERSION
#                manifest.env images.tar images.sha256
# --push also tags + pushes api/web to a registry (for online customers).
# Needs docker (buildx for a foreign --arch), git, tar, sha256sum.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "$HERE/lib.sh"

# Third-party images the stack runs; keep in sync with templates/docker-compose.yml.
THIRD_PARTY_IMAGES=(postgres:16-alpine redis:7-alpine caddy:2-alpine)

usage() {
  sed -n '2,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

parse_bundle_args() {
  REF=""; BVERSION=""; ARCH=$(host_arch); OUT="./dist"; PUSH=""
  while [ $# -gt 0 ]; do
    case $1 in
      --ref) REF=${2:?}; shift 2;;
      --version) BVERSION=${2:?}; shift 2;;
      --arch) ARCH=${2:?}; shift 2;;
      --out) OUT=${2:?}; shift 2;;
      --push) PUSH=${2:?}; shift 2;;
      -h|--help) usage; exit 0;;
      *) die "unknown option: $1";;
    esac
  done
  [ -n "$REF" ] || die "--ref is required (git tag, branch or commit)"
  [ -n "$BVERSION" ] || die "--version is required"
  is_valid_version "$BVERSION" || die "invalid version: $BVERSION"
  case $ARCH in amd64|arm64) ;; *) die "--arch must be amd64 or arm64";; esac
  [ -z "$PUSH" ] || is_valid_registry "$PUSH" || die "invalid --push registry: $PUSH"
}

main() {
  parse_bundle_args "$@"
  command -v docker >/dev/null || die "docker is required"
  local repo src work name stage
  repo=$(git -C "$HERE" rev-parse --show-toplevel)
  git -C "$repo" rev-parse --verify --quiet "$REF^{commit}" >/dev/null || die "unknown git ref: $REF"
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT

  log "exporting $REF"
  src="$work/src"
  mkdir -p "$src"
  git -C "$repo" archive "$REF" | tar -x -C "$src"

  local api_tag="$MLFLOW_BUNDLE_NAMESPACE/api:$BVERSION" web_tag="$MLFLOW_BUNDLE_NAMESPACE/web:$BVERSION"
  log "building images for linux/$ARCH (this is slow)"
  docker build --platform "linux/$ARCH" -f "$src/infra/docker/Dockerfile.api" -t "$api_tag" "$src"
  docker build --platform "linux/$ARCH" -f "$src/infra/docker/Dockerfile.ui" -t "$web_tag" "$src"

  local img
  for img in "${THIRD_PARTY_IMAGES[@]}"; do
    docker pull --platform "linux/$ARCH" "$img"
  done

  name="mlflow-$BVERSION-$ARCH"
  stage="$work/$name"
  mkdir -p "$stage/templates"
  log "saving images"
  docker save -o "$stage/images.tar" "$api_tag" "$web_tag" "${THIRD_PARTY_IMAGES[@]}"
  (cd "$stage" && sha256sum images.tar >images.sha256)

  cp "$HERE/install.sh" "$HERE/lib.sh" "$HERE/mlflowctl.sh" "$stage/"
  cp "$HERE/templates/docker-compose.yml" "$HERE/templates/Caddyfile" "$HERE/templates/config.env.template" "$stage/templates/"
  chmod +x "$stage/install.sh" "$stage/mlflowctl.sh"
  printf '%s\n' "$BVERSION" >"$stage/VERSION"
  {
    echo "BUNDLE_VERSION=$BVERSION"
    echo "BUNDLE_ARCH=$ARCH"
    echo "GIT_REF=$REF"
    echo "GIT_COMMIT=$(git -C "$repo" rev-parse "$REF^{commit}")"
    echo "BUILT_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } >"$stage/manifest.env"

  mkdir -p "$OUT"
  OUT=$(cd "$OUT" && pwd)
  tar -czf "$OUT/$name.tar.gz" -C "$work" "$name"
  (cd "$OUT" && sha256sum "$name.tar.gz" >>SHA256SUMS && sort -u -o SHA256SUMS SHA256SUMS)
  log "bundle: $OUT/$name.tar.gz ($(du -h "$OUT/$name.tar.gz" | cut -f1))"
  log "checksums: $OUT/SHA256SUMS  (ship both files)"

  if [ -n "$PUSH" ]; then
    log "pushing api and web to $PUSH"
    docker tag "$api_tag" "$PUSH/api:$BVERSION"
    docker tag "$web_tag" "$PUSH/web:$BVERSION"
    docker push "$PUSH/api:$BVERSION"
    docker push "$PUSH/web:$BVERSION"
  fi
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
