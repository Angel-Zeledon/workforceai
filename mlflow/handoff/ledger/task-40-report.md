# Task 40 report: labeled navigation and density pass

Branch feat/studio-v2-t40 (worktree sv2-t40). Base 5ccd07a9.

## Sidebar (Layout.tsx)
232px labeled sidebar (icon + 13.5px label, active = bg-accent-50 / text-accent-700, dark equivalents),
brand mark + "PyCaret Studio" wordmark on top, collapse toggle (PanelLeftClose/PanelLeftOpen) and
the unchanged user menu at the bottom. Collapsed = 56px icon rail with title/aria-label tooltips.
`sidebarCollapsed` in state/uiPrefs.ts revived (deprecation removed): now `boolean | null`, null = auto
(collapsed below 1280px, expanded at >= 1280px); persist version bumped to 3 (migration resets to null).
Groups are collapsible (chevron, aria-expanded) and remembered in localStorage key
`pycaret-nav-closed-groups` (try/catch). Mobile drawer shows the same groups with headers.
Main content max width is now 1280px.

### Nav group mapping
| Group | Items (conditions unchanged) |
|---|---|
| Build | Dashboard (ws home), Projects, Datasets; without workspace: Workspaces |
| Models | Model registry, Deployments, Monitoring, Drift |
| Automation | Schedules, Templates, Webhooks, Approvals, Lineage, Git |
| Workspace | Members, Connections, Secrets, LLM settings, Integrations (/admin/integrations, new nav entry for an existing route), Settings (was "Admin", /workspaces/:id/admin), API keys (always shown) |
| Admin (superuser only) | Platform users, Audit log, Queues & workers |

Notes: Pipelines and Notebooks are project-scoped routes (no workspace-level route exists, no routes were
changed), so they are reached through Projects, not as top-level nav items. "Experiments" likewise lives under
Projects. Lineage and Git moved to Automation (closest fit).

## Primitives (components/ui)
PageHeader (title, one-line subtitle, actions right, optional breadcrumb), Tabs (role=tablist, arrow/Home/End
keys, badge), Pagination + paginate() (20/page, "1-20 of N", prev/next).

## Before / after
| Page | Before | After |
|---|---|---|
| Pipeline Studio | Page-length stack: header, catalog + canvas + config grid, runs list | Viewport-fitting workspace (lg:h-[calc(100vh-8.5rem)]); catalog, canvas and config panel scroll inside; runs is a collapsed details footer; compact one-line header row |
| Step catalog | Tall cards per step with dtype chips and full-width Add button | Category accordions (first open, search expands all matches), one row per step (icon, name, truncated description, Add icon button), sticky search + category headers |
| Algorithms step | Long list and cards stacked on page | List and selected-cards columns scroll inside (viewport-bound), Train bar sticky |
| Step config panel | Grew with content | Bounded height, header fixed, body scrolls |
| Data profile columns | Master/detail with per-column list | Sortable table (name, type, missing, unique) with filter + count and expandable detail row; scrolls inside |
| RunDetail | 6 stacked sections | Tabs: Results, AI insights/Diagnosis, Request snapshot (count), Promoted versions |
| ProjectDetail | Data sources then experiments stacked | Tabs: Experiments (first, with count, paginated) and Data sources |
| Deployments, Registered models, Platform users | Unbounded tables, ad hoc headers | PageHeader + pagination at 20 rows |
| Audit log | Up to 200 rows in one table | Paginated 25/page (resets on filter change) |

## Not done (honest scope notes)
Remaining pages (TrialDetail 2.5k lines, TrialCompare, RunResults, ExperimentDetail, DeploymentDetail, Monitoring,
DriftDashboard, Connections, other admin pages, Schedules, Webhooks, Lineage etc.) did not get tabs/PageHeader in
this pass; they only inherit the 1280px max width and tighter main padding. Excluded files per the scope ruling
were not touched. PipelineStudio.tsx was run through prettier by mistake (formatting diff beyond the intended change).

## Tests
Layout (labels, groups, collapse persistence, group collapse persistence, superuser/workspace conditions),
PageHeader/Tabs/Pagination, StepCatalogPanel accordion + search, DataProfile columns table.

## Release notes
- CHANGED: Navigation is now a labeled, grouped sidebar (Build, Models, Automation, Workspace, Admin) that can be collapsed to an icon rail; its state is remembered.
- CHANGED: Pipeline Studio fits the screen; the step catalog is a compact accordion and panels scroll in place.
- CHANGED: Data profile columns are a sortable table with expandable details.
- CHANGED: Run detail and project detail use tabs; long lists (deployments, models, users, audit log) paginate.
- ADDED: PageHeader, Tabs and Pagination UI primitives.

## Fix round 1
Changes:
1. PipelineStudio.tsx reset to base and only the layout edits reapplied (diff vs base about 36 lines, original quoting).
2. Config panel: below xl it is a fixed right-side drawer (w-360, own scroll, inset-y-0, z-40); at xl it is the third grid column. Grid rows bounded (minmax(0,1fr)). Runs footer is a collapsed details with a max-h list. Test asserts container classes (PipelineStudio.test).
3. StepCatalogPanel: while searching every category with matches is forced open and toggles ignored; `toggled` cleared on every search change. Regression test added; unused `group` class removed.
4. RunDetail: tab logic extracted to runDetail.helpers.ts (runTabs, effectiveRunTab): user choice only if the tab still exists, otherwise default Diagnosis for failed runs (follows async load), Results otherwise. Helper tests added.
Minors: clampPage() applied in all Pagination callers (ProjectDetail, Deployments, RegisteredModels, AdminUsers, AuditLog); experiments badge empty while loading; ProjectDetail header comment updated; Tabs children re-indented in ProjectDetail/RunDetail; StepConfigPanel close uses lucide X; Settings nav matches /admin subpages but is not current on /admin/integrations (DestLink with excludePrefix, also drops aria-current); sticky "Pipeline (N steps)" header on the canvas panel; `canvas` color token (#f7f7f8) replaces the literal; tests for width-based sidebar default (matchMedia mock), Settings/Integrations highlighting, uiPrefs v2 to v3 migration, clampPage.

Command: cd apps/web && npm run typecheck && npm run lint && npx vitest run --testTimeout=30000
Output: typecheck exit 0; lint exit 0 (max-warnings 0); Test Files 37 passed (37), Tests 230 passed (230).
Note: the default 5s test timeout flaked on 2 heavy tests under full-suite load on this machine earlier; the suite was run with --testTimeout=30000.
