# Branch test-and-fix brief (2026-12-09, Mac)
Rules: read handoff/ledger/brief-int21b-session.md (all rules apply; Docker only for every runtime).
Goal: make YOUR branch's own tests pass in Docker before the final campaign, fixing code or tests (prefer fixing code when the test is right).
1. Find the files this branch added/changed: `git -C <wt> diff --name-only dc771df7...HEAD` (base int20 dc771df7).
2. Pytest: run the branch's new/changed test files + services/api/tests/test_error_codes.py + services/api/tests/test_public_api.py (and test_openapi*.py if present) with
   bash /Users/angel.z/Documents/angel/mlflow/handoff/testrig/run-py.sh <wt> <name>-pyN "<files> -q -x --no-header -p no:cacheprovider"
   (tests the COMMITTED HEAD: commit before each run; log in handoff/testrig/logs/<label>.txt; label must be unique: <name>-py1, -py2...).
   Engine tests (packages/engine/tests) and SDK/MCP tests (packages/*/tests) the same way.
3. Web: bash .../run-node.sh <wt> <name>-ciN apps/web "npx tsc -b --noEmit && npx eslint . --max-warnings 0 && npx vitest run <changed test files>"
   If docs/site pages changed: apps/site "npm run build" once at the end.
4. Iterate: read the log, fix, commit, rerun only what failed. Runs wait for a free slot (max 3 concurrent): that's normal.
   Failures that are clearly pre-existing on the base (not touched by your branch) -> list them, don't fix.
5. Final: append "## Branch tests (Docker) 2026-12-09" to your task report in handoff/ledger (main checkout) with exact totals per label and pre-existing failures. Commit. Never push. Short final message.
