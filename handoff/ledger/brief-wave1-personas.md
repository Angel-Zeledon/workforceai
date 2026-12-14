# Brief: persona wave 1 (2026-12-13)

Owner: "necesito tener todo lo que un data engineer, un data scientist, un data analyst, un ml engineer y agentic engineer en la app; tapar cada hueco y dejar todo super unido y fácil". Spec: handoff/research/personas-gaps-2026-12-13/waves.md (your package section + "Constraints every package carries" + "Collision rules for wave 1"), with matrix.md / unity.md for context. Decisions: handoff/ledger/decisions-2026-12-13.md.

Base: `feat/studio-v2-int22` at ac1c737b1 (Alembic head `b3d5f7a9c1e2`). Branch `feat/w1-<package>`, worktree `.worktrees/w1-<package>`. Not on your base yet (in flight, merged later): analyst dashboards/sql/reports/pivot, bi-semantic, bi-rls, agentcore, byomodel, helptips, deploytargets — where you need them, code against a `try`-import seam and say so in your report; don't copy their code.

Pre-assigned Alembic revision ids (down_revision `b3d5f7a9c1e2`; use only yours, only if you need a migration):
entity-graph b5fb209db1e8 · nav-personas a916cc235fe8 · inbox-activity b25549feb311 · de-transforms 9407b9c5d9e8 · api-only-ui a1a9698c40de · pred-to-data 18ee2bef8677 · requests-materialize e56a92c1cb12 · agents-ship 0d0593f1f307

Rules (owner, non-negotiable): clean-room (no copied code/text/UI, no `mlflow` package); deps only MIT/BSD/Apache-2.0/ISC/PSF, optional, listed in your report; en+es UI/errors/docs; "(?)" HelpTip/HelpLabel beside every field/column/concept (en+es, ≤320 chars, next to the label not inside <label>); coded errors en+es; OpenAPI tags registered; every new route classified in the central RBAC matrix (platform); evaluation caps via PlanLimits + PlanLimitsRead + Usage row, never "plan/upgrade/contact sales" wording; LLM advisory only; heavy work pushed down or to workers, never unbounded in the API process; never edit docs/revamp/; nothing about WorkforceAI. Commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; no push/merge/force/--no-verify/bare stash.
Tests: write pytest + vitest. Docker rig is saturated: run ONE combined Docker run at the very end (labels `w1-<pkg>-<n>`, PYTEST_ADDOPTS="--timeout=400", python and node runs per handoff/ledger/brief-c1-fix.md), fix, rerun only what failed. The integrated campaign will run everything again.
Done: report handoff/ledger/task-w1-<package>-report.md (+ committed copy) and release-notes section in handoff/ledger/release-notes-int21.md; reply ≤12 lines.

## Target (owner, 2026-12-13): "lo parcial y lo que falta hay que ponerlo en existe"
Every PARTIAL and ABSENT row in handoff/research/personas-gaps-2026-12-13/matrix.md must end REAL. In your report, list the matrix rows your package moved to REAL (persona + capability) and any row it touches that is still not REAL, with why.
