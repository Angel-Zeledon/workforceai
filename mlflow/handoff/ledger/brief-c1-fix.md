# Brief: fix campaign c1 failures (2026-12-13)

Campaign c1 tested int21 at d049b7c28 (int21 HEAD now 03a94e223, only report commits since).
Results: alembic OK, eng-1/3 OK, site + learn OK. Failures:
- API: ~146 failed + 12 errors of ~8,600 (list: handoff/ledger/c1-api-failures.txt; logs handoff/testrig/logs/c1-api-{1..6}.txt)
- engine: 3 failures (logs/c1-eng-2.txt)
- mcp-server: 101 failed (logs/c1-mcp.txt, e.g. KeyError 'list_notebook_servers')
- sdk: 2 collection errors (logs/c1-sdk.txt: `Serving` missing from mlflow_es, `JobRun` missing from mlflow_es.tracking)
- web: tsc (4 errors), lint (~20), vitest (74 failed), build (logs/c1-web-*.txt)

Most failures are integration losses (exports/registrations dropped by merges, two branches' changes not reconciled), not wrong tests. Fix the product code when the test is right; fix the test only when the test encodes behaviour that a later, deliberate change replaced (say why in the commit).

## Rules (owner, non-negotiable)
- Work ONLY in your assigned worktree `.worktrees/fix-c1-<area>` on branch `fix/c1-<area>` (base 03a94e223). Commit there, small commits, trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No push, no merge, no force, no --no-verify, no bare git stash.
- Touch only files needed for your area. If a root cause sits in another area, fix it minimally and say so in your report.
- Every test runs in Docker via `handoff/testrig` (never on the host):
  `cd /Users/angel.z/Documents/angel/mlflow/handoff/testrig && ./run-py.sh <worktree> <label> "<pytest args>"` → `logs/<label>.txt` ends with `EXIT rc`. It tests the committed HEAD: commit before running.
  Node: `./run-node.sh <worktree> <label> apps/web "npx tsc --noEmit -p . && npx eslint . && npx vitest run"`.
  Use labels `c1fix-<area>-<n>`. Run only the failing files, not the whole suite. Runs queue on shared slots; wait with Monitor on the log file, don't poll in a loop.
- No `mlflow` package, no copied code; deps only MIT/BSD/Apache/ISC/PSF (prefer no new deps). en+es for any UI/doc strings; HelpTips ≤320 chars; no Spanish `_many` keys; coded errors with en+es. Never edit docs/revamp/. Nothing about WorkforceAI.
- Done = your failing files pass in Docker. Write `handoff/ledger/task-c1fix-<area>-report.md` (what failed, root cause, fix, final run labels + counts, anything left) and reply with a ≤10-line summary.
