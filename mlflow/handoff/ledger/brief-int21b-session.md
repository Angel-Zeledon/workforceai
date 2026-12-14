# Session brief 2026-12-09 (Mac) — INT21b + finish PARTIAL branches

Repo root: /Users/angel.z/Documents/angel/mlflow  (macOS, 11 CPUs, 18 GB RAM, Docker available).
LEDGER = /Users/angel.z/Documents/angel/mlflow/handoff/ledger  (old briefs say C:\...\LEDGER: same files, now here).
RESEARCH = /Users/angel.z/Documents/angel/mlflow/handoff/research/dsmle-gaps-2026-12-09/
Worktrees: /Users/angel.z/Documents/angel/mlflow/.worktrees/sv2-<name>  (branch feat/studio-v2-<name>).
uv is at ~/.local/bin/uv (add to PATH: export PATH="$HOME/.local/bin:$PATH").

Read LEDGER/brief-common.md, brief-wave11.md (LICENSING hard rules) and your branch's
LEDGER/task-<name>-report.md + design-<name>.md first. The old VPS scripts (vpspy*.sh, vpsci*.sh) are NOT used.

Owner rules (non-negotiable):
- Product = mymlflow, a platform for data scientists / ML engineers. Full parity with big ML platforms.
- No `mlflow` package, no code/docs/UI copied from MLflow or any product (clean-room). New deps only
  MIT/BSD/Apache-2.0/ISC/PSF; list each new dep + license + version in your report.
- UI + docs en+es everywhere; HelpTips <= 320 chars; no Spanish `_many` keys; every OpenAPI tag registered with
  a description in openapi.py; every new error coded with en+es strings; evaluation accounts get every feature
  with clear volume caps (PlanLimits / PYCARET_EVALUATION_MODE) — no plan gating, no "plan"/"upgrade"/"contact sales" wording.
- NEVER edit docs/revamp/ (archive). Release-note text goes in LEDGER/release-notes-int21.md (append a section).
- Never edit WorkforceAI or anything outside your worktree. Never push, never touch main, never deploy.
- No bare `git stash`. Never kill processes by name.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`

Tests: the owner wants ONE full test campaign at the end on the integrated branch. Do NOT run the full suites.
Allowed checks: ast.parse of changed .py (warnings as errors), json.load of changed JSON, no control bytes < 0x20
(except TAB/LF) in the diff, no conflict markers, alembic single head (parse revision/down_revision). Write thorough
tests (pytest + vitest) even though they run later.

Editing-tool hazard: tools may turn "\n" in string literals into real newlines — grep your diff for control bytes.

At the end: write LEDGER/task-<name>-report.md (append a "## Session 2026-12-09 (Mac)" section if it exists):
what was built, what is not done, new deps, new env vars, migration ids (revision/down_revision), seams other
branches must connect, decisions for the owner. Commit everything; final message short.

OWNER RULE (2026-12-09): every language runtime, DB and tool (python, node, npm, tsc, eslint, pytest, postgres, redis)
runs inside Docker, never on the host. Test rig: handoff/testrig/ (run-py.sh <worktree> <label> "<pytest args>",
run-node.sh <worktree> <label> apps/web "<cmds>", services.sh up|down). Both test the COMMITTED HEAD.
