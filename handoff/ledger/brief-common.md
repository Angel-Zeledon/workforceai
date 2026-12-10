# Rules for every feature agent (mlflow, 2026-11-29)

Product: mlflow is an ML *lab for developers who do not do data science*: they should play and get results fast. Surfaces: web UI, public REST API, hosted MCP. Never mention an SDK / Python library / "pycaret" in UI or docs.
LEDGER = C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\studio-v2\.superpowers\sdd\2026-11-11-studio-v2 (read global-constraints.md; its "UI copy in English" line is superseded: UI is bilingual en+es, both locale files, plain words).
Visual: modern, compact, Geist, lucide line icons, no emojis, light + dark, usable at 375 px, a "?" HelpTip on every new technical term, reuse existing components and patterns (look at neighbouring pages first).
API: every new error is coded with en+es strings (test_error_codes.py must pass), OpenAPI descriptions, same auth/roles patterns as neighbours (viewer/editor/admin, demo accounts blocked from writes), rate limits on anything expensive, size caps. Migrations: new alembic revision on top of the current head of your branch (check `alembic heads` in code: single head), reversible, works on Postgres and SQLite.
Process: start by reading the relevant code; write a short design note LEDGER\design-<name>.md (what, API shape, UI, data model, limits, open questions) then implement in small commits. Each behaviour gets a test (pytest and/or vitest).
Verification ONLY on the VPS (the local PC has ~2 GB free: never run pytest/tsc/vitest/npm locally, never npm install; apps/web/node_modules may be missing locally, that's fine):
  bash LEDGER/vpspy.sh <worktree unix path> <label> "<test files>"   (pytest, committed HEAD)
  bash LEDGER/vpsci.sh <worktree unix path> <label> "<vitest files>"|ALL   (tsc + eslint + vitest, committed HEAD)
They share a lock with other agents, so runs may wait; run them in the background with long timeouts, never start the same label twice, and do not end while your own run is pending. Final: vpsci ALL + every pytest file you touched + services/api/tests/test_error_codes.py.
Hard rules: never push; no bare `git stash`; never kill processes by name; touch only your worktree and branch (no other repo, worktree or server; no SSH except through those scripts); no new runtime dependencies unless the brief allows; no secrets in code. Commit trailers:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014Zif8qPh748YujVcUML2KH
At the end write LEDGER\task-<name>-report.md and give a short final message: what was built, exact test totals on your final commit, what is not done or not verified, and decisions the owner should know about.
VPS queue etiquette (2026-12-07): every run you start waits in one shared FIFO queue for ~2 lanes; a run you no longer need still costs a lane. Start a new run only after your previous run of the same kind has reported (fix -> commit -> then rerun). Never start the same tests twice for consecutive commits; if you must, say so in your final message so the controller can cancel the stale one.
2026-12-07 NEW VPS METHOD (the PC is short on RAM; many local pollers get reaped): submit with `bash LEDGER/vpspy-submit.sh <wt> <label> "<files>"` / `bash LEDGER/vpsci-submit.sh <wt> <label> ALL` (returns immediately), then wait with ONE background `bash LEDGER/vpsfetch.sh <label1> <label2> ...` (polls once a minute, prints all logs at the end). The VPS has ONE lane now: expect long waits; never resubmit a label that has not finished.
2026-12-07 (later) NO LOCAL POLLING AT ALL: the PC kills long background shells for low RAM. After fixing, submit with vpspy-submit.sh / vpsci-submit.sh (new labels), write your report saying "submitted <labels>, awaiting controller", and FINISH. The controller reads the VPS logs and messages you with results. Logs of earlier runs are copied to LEDGER\logs\<label>.txt.

2026-12-07 RULE (twice broken): before submitting any VPS run, parse every Python file you changed:
`git diff --name-only <base>...HEAD -- '*.py' | xargs -r python -I -c "import ast,sys;[ast.parse(open(f,encoding='utf-8').read(),f) for f in sys.argv[1:]]"`.
Editing tools may turn "\n", "\t", "\b" inside string literals into REAL control characters; never write escape
sequences through a tool that unescapes — prefer chr(10)/re raw strings, and grep the diff for bytes < 0x20.
2026-12-08 RULE: parallel agents share the scratch folder — when saving a fetched VPS log, name the local file with your run label (e.g. log-<label>.txt), never a generic name, and re-check the label line at the top before acting on it.
