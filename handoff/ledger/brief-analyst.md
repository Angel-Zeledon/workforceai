# Brief: wave ANALYST (2026-12-13)

Owner decision (2026-12-13): the data-analyst profile and BI are in scope ("lo que haga la app más completa"). Goal: an analyst can drop BI/dashboard subscriptions. Builds on what exists: governed metrics (`metrics/`), ask-your-data (`ask_data`, plan-JSON, no LLM code), data prep recipes (`dataprep`), charts, shares/client portal, `sql_guard`, connectors, pipedag scheduler, email notifications. Read the existing module before adding a parallel one; extend, don't duplicate.

Base: `feat/studio-v2-int21` at a1a85d53b. Alembic head is `f7d2b4a6c8e1`; a new migration uses `down_revision = "f7d2b4a6c8e1"` and a fresh random 12-hex revision id (the integrator re-chains later).

## Rules (owner, non-negotiable)
- Work ONLY in your worktree `.worktrees/sv2-analyst-<name>` on branch `feat/studio-v2-analyst-<name>`. Small commits, trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. No push/merge/force/--no-verify/bare stash.
- Clean-room: no copied code, text or UI from any product (Metabase, Superset, Looker, Tableau, Power BI, MLflow…). No `mlflow` package. New deps only MIT/BSD/Apache-2.0/ISC/PSF and only if unavoidable (list them in your report with license). Prefer what's already in uv.lock / package-lock.
- en+es for every UI string and doc page; HelpTips ≤320 chars; no Spanish `_many` keys; every new error coded with en+es strings (register in the error catalog + `services/api/tests/_error_codes.py` if needed); every new OpenAPI tag registered with a description; RBAC: every new route classified in the central RBAC map (viewer read / member write / admin manage), workspace-scoped, demo-mode write block.
- Evaluation accounts get every feature with clear volume caps via `PYCARET_EVALUATION_MODE` (add cap fields to PlanLimits + `PlanLimitsRead`); never "plan", "upgrade" or "contact sales" wording.
- SQL: only read-only queries through the existing guard (`validate_readonly_query` / `limited_select`), row caps, statement timeouts. Never string-format user values into SQL; use bound parameters.
- Never edit docs/revamp/. Nothing about WorkforceAI.
- Tests only in Docker via `handoff/testrig` (see brief-c1-fix.md for commands). A full campaign (c2) has priority right now: run only YOUR new test files, labels `an-<name>-<n>`, at most one run at a time, and `PYTEST_ADDOPTS="--timeout=400"`. Web: one `run-node.sh` with tsc + eslint + vitest on your files.
- Done = your new tests pass in Docker; write `handoff/ledger/task-analyst-<name>-report.md` (what was built, routes, migrations, env vars, caps, deps, test labels + counts, gaps) + release-notes section in `handoff/ledger/release-notes-int21.md`; reply ≤10 lines.

## Finishing the PARTIAL analyst branches (2026-12-13, main session)
The enterprise session started these branches on top of `feat/studio-v2-enterprise` (int21 03a94e223 + enterprise). State: handoff/ledger/task-enterprise-report.md §1, §4, §8.
- FIRST step in your worktree: `git merge --no-ff feat/studio-v2-int21` (a1a85d53b, carries all campaign-c1 fixes, incl. the web tsc/lint fixes). Resolve conflicts keeping both sides; commit.
- Your migration hangs off `a8c2e4f6b1d3` (enterprise). Keep that down_revision; the integrator adds the Alembic merge migration. analyst-sql: its revision id `c4e6a8b0d2f1` collides with analyst-dash — sql MUST rename its revision to a fresh random 12-hex id (file name + `revision =`).
- Then finish to the "Done" bar above (backend + routes + RBAC + caps + web page wired in router/nav + i18n en+es + vitest + docs en+es + tests run in Docker).

## Owner rule (2026-12-13): help tips everywhere
Every concept on your screens (fields, metrics, settings, badges, column headers, jargon) gets a "(?)" HelpTip beside it: en+es, <=320 chars, plain language, opens on hover/focus/tap, placed next to the label (never inside <label>; use HelpLabel for form fields).
