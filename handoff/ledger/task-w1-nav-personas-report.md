# W1 nav-personas: information architecture, persona presets, role homes

Branch `feat/w1-nav-personas` (worktree `.worktrees/w1-nav-personas`), base int22 `ac1c737b1`.
Spec: `research/personas-gaps-2026-12-13/waves.md` §2, `unity.md` §2, §4, §5, §10. Nothing pushed.

## Built

**Backend (small).** Per-user, account-wide shell state `GET|PUT|DELETE /auth/me/ui-state[/{key}]`
(`api/ui_state.py`, own table `ui_state/models.py` `user_ui_states`, migration `a916cc235fe8`
down `b3d5f7a9c1e2`). Allow-listed keys, each with its own strict schema: `ui.persona`
(`personas` ⊂ de/ds/da/mle/ae, ordered, deduped; `dismissed`), `ui.recents` (≤20 items),
`ui.pins` (≤30), `ui.navGroups` (`open` per group id). 16 KB cap. Account routes (`/auth/` prefix:
exempt in the central RBAC matrix, asserted in the test), OpenAPI tag `ui-state`, coded errors
`ui_state_too_large|ui_state_invalid|ui_state_unknown_key` en+es, rows deleted with the account.
`user_project_states` (per project) was not suitable: the persona and recents are per person.

**Sidebar = seven groups** (`nav/routes.ts` `NAV_GROUPS`; `MAIN_NAV` is the flattened list):
Home (Home, Inbox, Requests) · Data (Datasets, Prepare data, Transformations, Feature store,
Labeling) · Analyze (Ask a question, SQL, Explore, Dashboards, Metrics, Semantic models, Reports,
Subscriptions, My customers) · Build (Projects, Project overview, Notebooks, Recipes, Runs,
Optimization, Training jobs, Statistical tests, Templates, Custom metrics & estimators) · AI (LLM
gateway, Prompts, Traces, RAG, Knowledge, Agents, Fine-tuning) · Ship (Models, Model packages,
Endpoints, Costs) · Automate (Workflows, Schedules) + Settings footer. Group headings open/close
(remembered in `ui.navGroups`); the group of the current page is always open. Collapsed rail = one
icon per group. Every route has one section; every section one group (tested).

**Persona presets** (`nav/personas.ts`, multi-select, first = primary): DE → Data, Automate;
DS → Build, Data; DA → Analyze, Data; MLE → Ship, Automate; AE → AI, Ship. Preset only reorders
and opens/closes groups, picks the role home and the mobile tabs; never hides, never grants
(decision 2026-12-13 #5). No persona = every group open, default order. Picker on first Home visit
("What do you mostly do?", Save / Not now) and in Account (`/account#persona`). Cached per user in
localStorage so the sidebar does not reorder after first paint.

**Role homes.** `/workspaces/:wsId` is now Home (`pages/home/WorkspaceHome.tsx`);
`pages/home/{De,Ds,Da,Mle,Ae}Home.tsx` built only from existing list APIs (data sources,
orchestration, schedules, runs, registry, deployments, approvals, metrics, tracking reports, LLM
endpoints/providers, prompts, RAG). Each: stat tiles, a "problems first" list, quick actions
(placeholders flagged "Soon"). Shared: "Needs your attention" (pending approvals, failed runs,
workflows whose last run failed, paused/pending endpoints), "Continue where you left off"
(recents recorded by the shell on entity pages: dataset, model, endpoint, run, project,
experiment, recipe; debounced server write) with pins, project strip. Several presets: "View as"
(`?as=`). Every block degrades to "—" on 403/absent features.

**Projects moved** to `/workspaces/:wsId/projects` (context switcher "All projects", palette
"New project", empty states updated); `/workspaces/:id?new=project` forwards there.

**Out of Models tabs → AI pages**: `/llm-endpoints`, `/prompts`, `/traces`, `/finetune`
(`pages/workplace/WorkplacePages.tsx`, existing panels). `/models?tab=llms|prompts|traces|finetune|agents`
redirect (query kept, e.g. `&trace=`). Trace→prompt and RAG→trace links point at the new pages.

**Settings split**: Settings keeps admin only (General, Members, Roles, Security, SSO, Usage |
Connections, Integrations, Workers & compute, Environments, Clients), sub-nav grouped, with a
"Moved out of Settings" block. Knowledge `/knowledge`, Metrics `/metrics`, Costs `/costs`,
Automation `/schedules`, Templates `/templates`, model breadth `/model-extensions`.
`/settings/<moved>` (and `#model-breadth`, `#scheduled-reports`, bi-semantic's future
`/settings/semantic`) redirect (`MOVED_SETTINGS_SECTIONS`). `/schedules`, `/templates` are pages
now (were legacy redirects). `/scheduled-reports` → `/subscriptions`.

**Placeholders for in-flight areas** (`nav/areas.ts`, `pages/AreaPlaceholder.tsx`): route, nav
item ("Soon" badge, not in the accessible name), crumb, page title, en+es text, who it is for and
what to use today. Plug-in = swap the element in `App.tsx` and drop `placeholder: true`:

| area | route | branch |
|---|---|---|
| Inbox | `/workspaces/:wsId/inbox` | inbox-activity |
| Requests | `/requests` | requests-materialize |
| Transformations | `/transforms` | de-transforms |
| SQL | `/queries` | analyst-sql (same path) |
| Explore | `/explore` | analyst-pivot (same path) |
| Dashboards | `/dashboards` | analyst-dash (same path, ids `workspace.dashboards`) |
| Semantic models | `/semantic-models` | bi-semantic (was a Settings section) |
| Subscriptions | `/subscriptions` | analyst-reports (was Settings > Automation #scheduled-reports) |
| Agents | `/agents` | agentcore + agents-ship (was a Models tab) |

**Dashboards collision (U§4)**: trackcompat boards are "Run charts" at `/workspaces/:wsId/runs/charts[/:dashId]`
(Runs section, registered: fixes the DS-13 orphan); BI owns `/dashboards`. File not renamed here
(INT22b renames it `RunBoards.tsx`; App.tsx imports it as `RunCharts`).

**Renames en+es (U§4)**: Recipes/Recetas (studio), Workflows/Flujos (DAG), Endpoints (deployments),
Models/Modelos (was "Saved models"), Statistical tests/Pruebas estadísticas, Ask a question/Hacer
una pregunta, Workers & compute/Equipos de cómputo, Run charts/Gráficas de ejecuciones,
Datasets (nav item). Nav, crumbs and page titles; page-internal H1s of other areas unchanged.

**Mobile**: bottom bar = Home + the primary persona's three groups (tab goes to the active page of
the group, else its first item) + More; the More sheet lists every group under the same headings
plus Settings and account links (`MobileTabBar` `moreGroups`). Responsive-first base for the PWA.

**Seams**: `<InboxBell/>` (`components/inbox/InboxBell.tsx`) mounts in the top bar and
`<InboxPanel wsId/>` (`components/inbox/InboxPanel.tsx`) on Home through `import.meta.glob`
as soon as inbox-activity adds the files (no import error before). `/go/:section` knows home,
projects and the new pages. Palette keywords for the new pages.

**Help tips** (en+es, ≤320): `workspace.home|persona|recents|attention|quickActions|navGroups|comingArea|runCharts`.
**Docs** en+es: new `getting-started/menu-and-home`; `getting-started/tour` updated (es re-stamped).

## Files
Shell owned: `nav/routes.ts`, `nav/settingsSections.ts`, `App.tsx`, `components/Layout.tsx`,
`components/MobileTabBar.tsx`, `i18n/locales/*/nav.json`, `pages/home/*`, `pages/RegisteredModels.tsx`,
`pages/WorkspaceSettings.tsx`, `pages/AccountSettings.tsx`. New: `nav/personas.ts`, `nav/areas.ts`,
`nav/useTrackRecents.ts`, `state/uiState.ts`, `api/uiState.ts`, `components/personas/PersonaPicker.tsx`,
`pages/AreaPlaceholder.tsx`, `pages/workplace/WorkplacePages.tsx`, `i18n/locales/*/home.json`
(new namespace `home` in `resources.ts`). Touched lightly: `CommandPalette.helpers.ts`,
`ContextSwitcher.tsx`, `AIAdvisorWidget.tsx`, `WorkspaceRuns.tsx`, `UseCaseTemplates.tsx`,
`Reports.tsx`, `Dashboards.tsx`/`DashboardView.tsx` (2 links), `TraceDetailView.tsx`,
`ragops/{Playground,Conversations}Tab.tsx`, `nav/go.ts`, `boards.json`, `reports.json`,
`common.json` page titles. Backend: `api/ui_state.py`, `ui_state/`, migration, one line each in
`app.py`, `openapi.py`, `db/__init__.py`, `api/auth.py`, `errors.json` en/es.

## Integrator notes (merge with P0 / other wave-1 branches)
- App.tsx: replace each `<AreaPlaceholder area=...>` element with the branch page; drop
  `placeholder: true` in `NAV_GROUPS`. Branches that added nav children / Models tabs / Settings
  sections (analyst-dash `children` under Reports, agentcore Models tab `agents`, bi-semantic
  `semantic` section, analyst-reports `#scheduled-reports` area, deploytargets Compute area) must be
  resolved toward this IA: their pages go to the routes above; deploy targets stay in
  Settings > Workers & compute until ops-fleet folds them into Endpoints.
- Route ids kept stable for `workspace.dashboards`, `workspace.queries`, `workspace.explore`.
- `RunCharts` lazy import must point at `RunBoards.tsx` after the INT22b rename.
- Alembic: `a916cc235fe8` off `b3d5f7a9c1e2` (one more head for the merge migration).
- No new dependencies.

## Tests
All runs in Docker (`handoff/testrig`). Labels `w1-nav-personas-1..5` (+ `-base-dash`).
- **pytest** (`-1`, `-3`): `test_ui_state.py` 5/5 pass; `test_project_state.py`, the migration test and the rest pass. Of 103 tests, 7 fail, and none of them touch this branch's backend changes (route, table, migration, test, one-line hooks):
  - Fixed in int22 after base `ac1c737b1`: `test_every_route_is_classified` (workspace-ownership tag, `55eda3498`); the three `test_error_codes` failures (`scale_dataset_too_large_for_memory`, `837c916c6`).
  - Still failing on the base, no later fix found: `test_reads_need_read_permissions` (evidence-packs `audit.read`) and the two `annotator` role tests. `authz.py` is untouched here.
- **web full run** (`-2`): tsc clean. eslint: 2 errors, both outside this branch (`ArtifactBrowser` unknown rule, `WorkspaceMembers` duplicate key); only warnings in changed files. vitest: 21 files failed.
  - Mine: all fixed and re-run green (`-4`: tsc + eslint on changed files, 20 nav/shell/page files, 396/399; `-5`: 33/34).
  - Not mine: es/errors (`ragops_eval_too_many` ends in `_many` and is filtered by the mirror test); es/boards (`<nombre>` placeholders); ComputePools, NotebookServers, NewTrainingJob, RegistryGovernance, TrainingEnvironments, WorkspaceMembers.customRoles, FeaturePlatformPanels, EnvironmentBuilds; automation/deploy/models i18n (pages not touched).
  - `Dashboards.test` "creates a dashboard…" fails identically on the int22 head (`w1-nav-personas-base-dash`).
- Tests rewritten deliberately for the new IA: Layout (sidebar groups, rail, mobile per persona), Layout.a11y, Layout.i18n, stableNav, resolve, CommandPalette(+actions), RouteEffects, sharedUi.i18n, WorkspaceSettings, App.routing (moved-page redirects), Dashboards (Run charts URLs).
- New: `nav/personas.test.ts`, `pages/home/WorkspaceHome.test.tsx`, `pages/AreaPlaceholder.test.tsx` (+ moved Models tabs redirects), `services/api/tests/test_ui_state.py`.

Licence / deps: none added. Clean-room: all code and text written here.

## Matrix rows
Moved to REAL by this package:
- DS-13 (run-metric dashboards orphan route): "Run charts" at `/workspaces/:wsId/runs/charts`, registered (nav section Runs, crumb, title, palette).
- unity U§2 (one home), U§4 (renames + Dashboards collision on the nav side), U§5 (IA per persona + presets), U§10 "Settings used as a workplace": done.

Touched but not REAL yet (they need the in-flight branch; route, nav entry and redirect are ready):
- DA-11 scheduled reports (out of Settings → `/subscriptions` placeholder; analyst-reports page, sources not wired).
- DA-10 semantic model (`/settings/semantic` → `/semantic-models` placeholder; bi-semantic).
- AE-16 / AE-20 agents (out of the Models tabs → `/agents` placeholder; agentcore + agents-ship).
- DE-6 transforms, DA-27 requests, DE-27 / MLE-30 inbox: placeholders only (de-transforms, requests-materialize, inbox-activity). The inbox bell and panel mount as soon as their files exist.
- DA-24 mobile view: the shell is responsive (persona tabs, grouped More sheet), but dashboards still have no mobile layout (PWA wave next).
- U§9 onboarding: the persona question exists; per-persona checklists and sample packs belong to onboarding-personas (wave 2).
