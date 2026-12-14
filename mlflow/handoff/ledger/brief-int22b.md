# Brief: INT22b integration (2026-12-13)

Work in worktree `.worktrees/sv2-int22`, branch `feat/studio-v2-int22` (HEAD c825a5f1e). Same rules as INT22 (task-int22-report.md): `--no-ff` merge commit per branch, "INT22b: merge <branch>", trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`, no push/force/--no-verify/bare stash, never docs/revamp, nothing about WorkforceAI. Copy each branch's task report into the main checkout handoff/ledger if missing there.

## Merge now (all finished, clean), in this order
feat/w1-nav-personas (shell owner, first) → feat/w1-entity-graph → feat/w1-inbox-activity → feat/studio-v2-helptips → feat/w1-api-only-ui → feat/w1-de-transforms → feat/studio-v2-byomodel → feat/studio-v2-bi-rls → feat/studio-v2-bi-semantic → feat/studio-v2-analyst-dash → feat/studio-v2-analyst-pivot → feat/studio-v2-analyst-reports → feat/studio-v2-agentcore → feat/w1-agents-ship → feat/learn-professions.
LATER (controller will message you): feat/studio-v2-analyst-sql, feat/w1-connectors, feat/studio-v2-deploytargets, feat/w1-pred-to-data, feat/w1-requests-materialize.

## Integration duties
- Alembic: one linear chain again, unique ids (analyst-dash and analyst-sql both had c4e6a8b0d2f1 — sql renamed to e7b3d9f1a5c8; agents-ship used a tuple down_revision as a merge point — make it linear). Single head; upgrade/downgrade from prod head e8b2d4f6a1c3 clean.
- Shell: nav-personas owns App.tsx/routes.ts/Layout.tsx. Replace each placeholder with the real page as branches land (Dashboards, Explore, SQL, Scheduled reports → Settings>Automation per reports branch or as nav-personas intends, Semantic models, Agents, Inbox bell in Layout, Transforms, Requests). Move agentcore's Models "Agents" tab, bi-semantic's Settings section and analyst-reports' Settings area to the new routes. nav-personas renamed metric dashboards to "Run charts" at /runs/charts; analyst-dash owns /dashboards — keep routeCoverage green.
- Central RBAC matrix: classify every new route of every merged branch (byomodel has its own model_upload/permissions.py — fold into the central matrix; analyst-reports' 10 routes; etc.). test_every_route_is_classified must pass.
- RLS wiring (bi-rls report has the calls viewer_for / secure_frame / secure_sql / guard_raw_access): SQL editor (when merged), pivots, dashboards, scheduled reports (per-recipient viewer for emailed reports), ask-data, semantic model queries, dataset downloads, SQL preview and every other raw read path. Dashboard HTML embed page using bi-rls embed tokens.
- Seams: dashboards.query_seam.register_runner from analyst-sql (when merged) + "saved SQL query" mode in PanelDialog + global filters for saved-query panels; scheduled reports ReportSource for dashboards + saved queries; entity-graph kinds/page URLs and `?node=` deep link match nav-personas routes; mount LineageSidePanel on DeploymentDetail and RunDetail; activity.emit stubs → real inbox-activity module; agent approvals into inbox; byomodel artifact-signing hook → artifact_integrity; agents-ship chat embed token vs bi-rls tokens (keep separate, document).
- Error codes: keep scale_dataset_too_large_for_memory in tests/_error_codes.py EXTRA + its en/es strings (int22 version); remove any `_many`-suffixed codes (ragops renamed; dashboard_panel_filter_limit). helpCoverage test must pass for every merged branch's tips.
- apps/learn and apps/site: `npm run lint` uses `next lint` (gone in Next 16) → switch to eslint CLI with a flat config.
- Delete any `*-E` files brought back by merges.
- PlanLimitsRead sync test, OpenAPI tags test, demo-mode restrictions (guardrails routes) must pass.
- Fix base failures still open: evidence-packs read permission (if still failing), demo restriction on guardrails routes.

## Checks (Docker rig, 4 slots / 2 node now)
Cheap checks per merge; at the end: tsc + eslint + full vitest (--poolOptions.forks.maxForks=3), alembic chain test, and pytest on the merged branches' test files + authz/error-codes/openapi/plan-limits tests. Do NOT run the full API campaign — the controller runs campaign c3 on your HEAD. Labels int22b-<n>.
Done = all "merge now" branches merged, single head, no conflict markers, tsc/eslint/vitest green, targeted pytest green. Update handoff/ledger/task-int22-report.md with an INT22b section (+ committed copy). Reply ≤12 lines. Then wait for the controller's message with the LATER branches.
