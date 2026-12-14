#!/bin/bash
# summary.sh <prefix>  -> PASS/FAIL per label from logs/<prefix>-*.txt, with the failing test ids / tool errors.
# Exit 1 when any label FAILs or is still running/incomplete.
HERE=$(cd "$(dirname "$0")" && pwd); PFX=${1:?prefix}
# Labels whose failure is known/pre-existing and does not gate (reason printed). Edit as the baseline changes.
known() { case "$1" in
  *-site-lint|*-learn-lint) echo "no eslint config + 'next lint' removed in Next 16 (pre-existing, ledger task-academy2-report)";; esac; }
bad=0; n=0; pass=0
for f in $(ls "$HERE/logs/$PFX"-*.txt 2>/dev/null | sort -V); do
  L=$(basename "$f" .txt); n=$((n+1))
  ex=$(grep -E '^EXIT [0-9]+' "$f" | tail -1 | awk '{print $2}')
  sumline=$(grep -E '(passed|failed|error)s?.* in [0-9.]+s|Tests +[0-9]|built in|ALEMBIC ALL OK|Compiled successfully|Generating static pages' "$f" | tail -1 | cut -c1-110)
  if [ -z "$ex" ]; then printf 'RUNNING  %-28s (no EXIT line yet)\n' "$L"; bad=$((bad+1)); continue; fi
  if [ "$ex" = 0 ] || [ "$ex" = 5 ]; then
    pass=$((pass+1)); printf 'PASS     %-28s %s%s\n' "$L" "$sumline" "$([ "$ex" = 5 ] && echo ' [no tests selected]')"; continue; fi
  k=$(known "$L")
  if [ -n "$k" ]; then pass=$((pass+1)); printf 'KNOWN    %-28s exit %s  (%s)\n' "$L" "$ex" "$k"; continue; fi
  bad=$((bad+1)); printf 'FAIL     %-28s exit %s  %s\n' "$L" "$ex" "$sumline"
  # pytest: short summary ids; vitest: FAIL lines; tsc: error TS; eslint: file + error lines; alembic: last === step
  grep -E '^(FAILED|ERROR) ' "$f" | sed 's/^/           /' | cut -c1-200 | head -40
  grep -E '^ *(FAIL|×) .*(test|spec)' "$f" | sed 's/^/           /' | cut -c1-200 | head -20
  grep -E 'error TS[0-9]+' "$f" | sed 's/^/           /' | cut -c1-200 | head -15
  grep -E '^ +[0-9]+:[0-9]+ +error' -B0 "$f" | sed 's/^/           /' | cut -c1-200 | head -10
  if grep -q '^=== ' "$f"; then echo "           last alembic step: $(grep '^=== ' "$f" | tail -1)"; fi
  if ! grep -qE '^(FAILED|ERROR) |error TS|^ +[0-9]+:[0-9]+ +error|^ *(FAIL|×)' "$f"; then
    echo "           --- log tail ---"; tail -12 "$f" | sed 's/^/           /' | cut -c1-200; fi
done
echo "----"; echo "$n labels: $pass ok, $bad not ok"
[ $n -gt 0 ] && [ $bad -eq 0 ]
