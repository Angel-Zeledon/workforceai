# Brief: INT22c final integration + safety run (2026-12-14)

Worktree `.worktrees/sv2-int22`, branch `feat/studio-v2-int22` (HEAD e96d35a25). Same rules as INT22/INT22b (handoff/ledger/brief-int22b.md, task-int22-report.md): one `--no-ff` "INT22c: merge <branch>" commit per branch, trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, no push/force/--no-verify/hook tricks/bare stash, never docs/revamp, nothing about WorkforceAI.

## Merge now (finished, clean)
feat/w1-connectors (b65cbb797) → feat/studio-v2-deploytargets (96819b0ba) → feat/w2-catalog → feat/w2-api-ui-rest → feat/w2-bi-depth → feat/w2-onboarding-personas → feat/w3-ui-review → feat/w3-pwa-mobile → feat/w3-science-tools.
LATER (controller will message): feat/w2-rag-connectors, feat/w2-genai-compat, feat/w2-ops-fleet, feat/w2-perm-coherence, feat/w3-collab-notebooks.

## Duties
- Alembic: one linear chain, unique ids, single head (several branches chained off 18ee2bef8677 or merged heads — linearize). Upgrade/downgrade from prod head e8b2d4f6a1c3 on SQLite AND Postgres (TEST_PG_URL via handoff/testrig services.sh).
- uv.lock / package-lock.json conflicts (connectors, science, collab deps): regenerate INSIDE Docker only (handoff/testrig/run-sh.sh). Record every new dep + license in handoff/ledger/deps-int21.md (yjs/lib0/isomorphic.js MIT; rdkit BSD; pint BSD; connector drivers per task-w1-connectors-report.md).
- RBAC: every new route classified (test_every_route_is_classified). OpenAPI tags. PlanLimitsRead sync. help coverage test. No `_many` codes. error-codes orphan test (known: `report_rls_denied` orphan from analyst-reports — fix).
- Seams: perm-coherence (when merged) applies to catalog/science/collab resources too; catalog search uses entity-graph + permission filtering; ui-review terminology vs nav-personas names (keep one canonical set from ui-glossary.md); onboarding links valid; science page in nav (Analyze or own "Science" group per nav-personas IA).
- Known base failures to fix: 8 in test_ragops_api.py/test_ragops_core.py on int22 (see rag-connectors baseline), test_managed_compute.py failures (ops-fleet saw 9 — verify), demo/guard tests.

## Safety run (owner: no full campaigns; web Docker tests skipped except ONE build)
At the end, on your HEAD, in Docker:
1. ONE web job: `npx tsc --noEmit -p . && npx eslint . && npm run build` in apps/web (no vitest). Fix every tsc/eslint/build error (ui-review bulk edits may have left duplicate/unused imports).
2. apps/site and apps/learn: typecheck + build.
3. Python: py_compile of all changed files; pytest on test_authz_routes.py test_error_codes.py test_openapi*.py test_plan_limits*.py test_demo*.py test_migration*.py + the ragops files above; API boot smoke (create_app() + GET /api/v1/health).
4. Alembic chain on Postgres.
Done = all LATER branches merged too, single head, the safety run green. Update handoff/ledger/task-int22-report.md with an INT22c section + "pending in prod" list (aggregate every branch report's pending items). Reply ≤12 lines.
