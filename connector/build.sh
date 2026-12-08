#!/usr/bin/env sh
# Cross-compiles the connector (one static binary per system) into connector/dist/.
# Usage: connector/build.sh [version]     (also: make connector-dist)
# The backend serves the files of that folder at /api/v1/connector/download/<name> when CONNECTOR_DIST_DIR points to it.
set -eu
cd "$(dirname "$0")"
VERSION="${1:-$(git describe --tags --always 2>/dev/null || echo dev)}"
OUT=dist
rm -rf "$OUT" && mkdir -p "$OUT"
build() { # os arch file
  echo "-> $3"
  GOOS="$1" GOARCH="$2" CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -X main.Version=$VERSION" -o "$OUT/$3" .
}
build linux amd64 connector-linux-amd64
build linux arm64 connector-linux-arm64
build windows amd64 connector-windows-amd64.exe
build darwin arm64 connector-darwin-arm64
build darwin amd64 connector-darwin-amd64
( cd "$OUT" && { sha256sum connector-* > SHA256SUMS 2>/dev/null || shasum -a 256 connector-* > SHA256SUMS; } )
echo "Listo: connector/dist ($VERSION)"
