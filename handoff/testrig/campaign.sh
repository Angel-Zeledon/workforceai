#!/bin/bash
# campaign.sh <worktree> <prefix> [options]   -- the FINAL test campaign, all in Docker, via the slot system.
#
#   Tests the COMMITTED HEAD of <worktree> (git archive). Labels: <prefix>-api-1..N, <prefix>-eng-1..M, <prefix>-sdk,
#   <prefix>-mcp, <prefix>-web-{tsc,lint,test,build}, <prefix>-site-{typecheck,lint,build},
#   <prefix>-learn-{typecheck,lint,check-shared,build}, <prefix>-alembic.  Logs: logs/<label>.txt.
#   Every job takes a slot (max 3 concurrent across all agents, see slot.sh) so launching all at once is fine.
#
# Options (env or flags):
#   --only LIST      comma list of groups to run: api,eng,sdk,mcp,web,site,learn,alembic   (default: all)
#   --api-shards N   default 6        --eng-shards N   default 3
#   -k EXPR          pytest -k filter for every pytest shard (smoke/validation; shards with 0 selected = EXIT 5 = ok)
#   --xdist N        use pytest-xdist -n N inside each shard (only if installed in the image; default off: shards are
#                    memory-limited to 2.5 GB and the shards already parallelise)
#   --keep-pg        do not tear the alembic postgres down
# Env: PROD_HEAD (alembic head of prod = INT19 bb5097d5, default e8b2d4f6a1c3)
#
# Then:  ./summary.sh <prefix>      (PASS/FAIL per label, failing test ids)
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
WT=${1:?usage: campaign.sh <worktree> <prefix> [options]}; PFX=${2:?prefix}; shift 2
ONLY=api,eng,sdk,mcp,web,site,learn,alembic; APIN=6; ENGN=3; KEXPR=""; XD=0; KEEPPG=0
while [ $# -gt 0 ]; do case "$1" in
  --only) ONLY=$2; shift 2;; --api-shards) APIN=$2; shift 2;; --eng-shards) ENGN=$2; shift 2;;
  -k) KEXPR=$2; shift 2;; --xdist) XD=$2; shift 2;; --keep-pg) KEEPPG=1; shift;;
  *) echo "unknown option $1"; exit 2;; esac; done
PROD_HEAD=${PROD_HEAD:-e8b2d4f6a1c3}
want() { case ",$ONLY," in *",$1,"*) return 0;; esac; return 1; }
mkdir -p "$HERE/logs"; rm -f "$HERE/logs/$PFX"-*.txt "$HERE/logs/$PFX.pids"
T0=$(date +%s)
echo "campaign $PFX on $(git -C "$WT" rev-parse --short HEAD) ($(git -C "$WT" rev-parse --abbrev-ref HEAD))  only=$ONLY"
git -C "$WT" status --porcelain | grep -q . && echo "NOTE: worktree has uncommitted changes; only the COMMITTED HEAD is tested"

# pytest image once (parallel jobs would otherwise all try to build it)
if want api || want eng || want sdk || want mcp || want alembic; then "$HERE/build-py.sh" "$WT" >/dev/null || { echo "image build failed"; exit 9; }; fi

PIDS=()
launch() { "$@" >/dev/null 2>&1 & PIDS+=($!); }

# ---- greedy size-balanced split of test files into N shards (prints one shard per line, space-separated paths)
shards() { # <dir> <N>
  git -C "$WT" ls-tree -r -l HEAD "$1" | awk '{ s=$4; $1=$2=$3=$4=""; sub(/^ +/,""); print s"\t"$0 }' \
   | grep -E "/test_[^/]*\.py$" | sort -t$'\t' -k1,1nr \
   | awk -F'\t' -v n="$2" 'BEGIN{for(i=1;i<=n;i++)sz[i]=0} {m=1; for(i=2;i<=n;i++) if(sz[i]<sz[m]) m=i; sz[m]+=$1; f[m]=f[m]" "$2} END{for(i=1;i<=n;i++) print f[i]}'
}
PYOPTS="-q -p no:cacheprovider --tb=short -rfE"
[ -n "$KEXPR" ] && PYOPTS="$PYOPTS -k '$KEXPR'"
# xdist is in uv.lock (packages/engine [test] extra); enable only when requested AND importable in the image
[ "$XD" != "0" ] && PYOPTS="$PYOPTS \$(python -c 'import xdist' 2>/dev/null && echo '-n $XD')"

pyshards() { # <dir> <N> <label-stem>
  local i=0 files
  while IFS= read -r files; do i=$((i+1)); [ -z "$files" ] && continue
    echo "  $3-$i: $(echo $files | wc -w | tr -d ' ') files"
    launch "$HERE/run-py.sh" "$WT" "$PFX-$3-$i" "$PYOPTS$files"
  done < <(shards "$1" "$2")
}

want api && pyshards services/api/tests "$APIN" api
want eng && pyshards packages/engine/tests "$ENGN" eng
want sdk && launch "$HERE/run-py.sh" "$WT" "$PFX-sdk" "$PYOPTS packages/sdk-python/tests"
want mcp && launch "$HERE/run-py.sh" "$WT" "$PFX-mcp" "$PYOPTS packages/mcp-server/tests"

# ---- node apps (npm ci inside each job; the npm cache volume is shared)
if want web; then
  launch "$HERE/run-node.sh" "$WT" "$PFX-web-tsc"   apps/web "npx tsc -b --noEmit"
  launch "$HERE/run-node.sh" "$WT" "$PFX-web-lint"  apps/web "npx eslint . --max-warnings 0"
  launch "$HERE/run-node.sh" "$WT" "$PFX-web-test"  apps/web "npx vitest run"
  launch "$HERE/run-node.sh" "$WT" "$PFX-web-build" apps/web "npm run build"
fi
if want site; then
  launch "$HERE/run-node.sh" "$WT" "$PFX-site-typecheck" apps/site "npm run typecheck"
  launch "$HERE/run-node.sh" "$WT" "$PFX-site-lint"      apps/site "npm run lint"
  launch "$HERE/run-node.sh" "$WT" "$PFX-site-build"     apps/site "npm run build"
fi
if want learn; then
  launch "$HERE/run-node.sh" "$WT" "$PFX-learn-typecheck"    apps/learn "npm run typecheck"
  launch "$HERE/run-node.sh" "$WT" "$PFX-learn-lint"         apps/learn "npm run lint"
  launch "$HERE/run-node.sh" "$WT" "$PFX-learn-check-shared" apps/learn "npm run check-shared"
  # --webpack: the memory note (Turbopack broke on a junctioned node_modules); harmless on Linux, matches the VPS recipe
  launch "$HERE/run-node.sh" "$WT" "$PFX-learn-build"        apps/learn "node scripts/gen-diagrams.mjs && npx next build --webpack"
fi

# ---- alembic: fresh postgres (isolated, own network) + sqlite
if want alembic; then
  "$HERE/services.sh" pg "$PFX" >/dev/null
  A='cd services/api'
  U='postgresql+psycopg://test:test@pg:5432/test'
  step() { echo "echo; echo '=== $1'; $2"; }
  CMDS="$A
n=\$(alembic heads | grep -c '(head)'); echo \"heads: \$n\"; [ \"\$n\" = 1 ]
export ALEMBIC_URL=$U
$(step "PG base -> prod head $PROD_HEAD" "alembic upgrade $PROD_HEAD && alembic current | grep -q $PROD_HEAD")
$(step "PG prod head -> head" "alembic upgrade head && alembic current | grep -q '(head)'")
$(step "PG head -> downgrade to prod head" "alembic downgrade $PROD_HEAD && alembic current | grep -q $PROD_HEAD")
$(step "PG prod head -> head again" "alembic upgrade head && alembic current | grep -q '(head)'")
$(step "PG full downgrade to base (informational)" "(alembic downgrade base && echo downgrade-base-ok) || echo 'WARN: downgrade to base failed (not a gate)'")
export ALEMBIC_URL=sqlite:////tmp/campaign.db
$(step "SQLite upgrade head" "alembic upgrade head && alembic current | grep -q '(head)'")
echo; echo 'ALEMBIC ALL OK'"
  ( "$HERE/run-sh.sh" "$WT" "$PFX-alembic" "mm-$PFX" "$CMDS" >/dev/null 2>&1
    [ "$KEEPPG" = 1 ] || "$HERE/services.sh" pgdown "$PFX" >/dev/null 2>&1 ) &
  PIDS+=($!)
fi

echo "launched ${#PIDS[@]} jobs; waiting (jobs queue for the 3 shared slots)..."
for p in "${PIDS[@]}"; do wait "$p"; done
echo "campaign $PFX finished in $(( $(date +%s) - T0 ))s"
"$HERE/summary.sh" "$PFX"
