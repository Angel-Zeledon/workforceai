#!/bin/bash
# build-py.sh <worktree>  -> builds mymlflow-pytest:<lockhash> (no-op if it exists). Prints the tag.
set -euo pipefail
WT=${1:?worktree}; HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/extras.sh"
H=$( (echo "$UV_EXTRAS"; cat "$HERE/Dockerfile.pytest"; cat "$WT/uv.lock" "$WT"/pyproject.toml $(git -C "$WT" ls-files '*pyproject.toml' | sed "s#^#$WT/#")) | shasum | cut -c1-12)
TAG=mymlflow-pytest:$H
LK=/tmp/mymlflow-testrig-slots/build-${TAG#*:}; mkdir -p /tmp/mymlflow-testrig-slots
until mkdir "$LK" 2>/dev/null; do p=$(cat "$LK/pid" 2>/dev/null); [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null && rm -rf "$LK"; sleep 10; done; echo $$ > "$LK/pid"; trap 'rm -rf "$LK"' EXIT
if ! docker image inspect "$TAG" >/dev/null 2>&1; then
  CTX=$(mktemp -d); mkdir -p "$CTX/ctx"
  (cd "$WT" && git ls-files 'pyproject.toml' 'uv.lock' '*pyproject.toml' '*README.md' 'LICENSE*' | tar cf - -T - ) | tar xf - -C "$CTX/ctx"
  cp "$HERE/Dockerfile.pytest" "$CTX/"
  docker build -q --build-arg UV_EXTRAS="$UV_EXTRAS" -t "$TAG" -f "$CTX/Dockerfile.pytest" "$CTX" >&2
  rm -rf "$CTX"
fi
echo "$TAG"
