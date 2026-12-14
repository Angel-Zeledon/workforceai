# Task N0 — navigation core (report)

Branch `feat/studio-v2-n0` (worktree `.worktrees/sv2-n0`), base `27c949dd`. Commit: `b996c6a7`.
Spec: `docs/superpowers/specs/2026-11-21-navigation-design.md` (section 4, N0).
Usage guide for N1-N13: `docs/superpowers/specs/2026-11-21-navigation-n0-api.md`.

## What landed (apps/web)

| File | What |
|---|---|
| `src/nav/routes.ts` (new) | Route registry: 55 entries (every route in `App.tsx` plus the spec's new `project.runs`, `workspace.settings`, `workspace.settingsSection`). Each: `id`, `path`, `level` (workspace / project / auto / global / account / admin / public), `section`, `title` (document.title key), `crumb` (static `nav:crumbs.*` key or resolver), `parent`. Also `PROJECT_NAV` (6), `WORKSPACE_NAV` (4), `SETTINGS_NAV`, `navItemsFor(level)` with lucide icons, `displayExperimentName()` (hides `pipeline-studio:`). |
| `src/nav/resolve.ts` (new) | Pure logic: `matchRoute` (ranked, via `matchRoutes`), `resolveNav` (level / section / ids from path, then `?project=`, then loaded entities), `hrefFor`, `sectionHref`, `buildBreadcrumbs`, `parentCrumb`. |
| `src/nav/useNavContext.ts` (new) | Hook: matched route + effective level/section + `wsId`/`projectId` + entities (workspace, project, run, trial, deployment, model, pipeline, dataset, experiment), fetched with the **same query keys the pages use**. Flat URLs resolve: `/runs/:id` -> run's project; `/deployments/:id` -> workspace from the deployment, project via its run (or its model). |
| `src/nav/useBreadcrumbs.ts`, `src/nav/Breadcrumbs.tsx` (new) | `useBreadcrumbs()`, `<Breadcrumbs />` (nav/ol, links, `aria-current="page"`, only the current crumb under md), `<BreadcrumbHost>` + `useBreadcrumbHost()` (shell owns the trail). |
| `src/nav/useUrlTab.ts` (new) | `?tab=` tabs: `value`, `setValue` (replace), `tabsProps` for `<Tabs>`, `panelProps`, `hrefFor`. Default tab keeps the URL clean; unknown/disabled values fall back. |
| `src/nav/lastProject.ts` (new) | Last-project memory, per user, localStorage in try/catch: `rememberProject`, `rememberWorkspace`, `forgetProject`, `landingPath` (last project -> last workspace -> `/`), `workspaceLandingPath`, `useTrackLastProject()` (records only after the project/workspace loaded). **Not wired** (N1). |
| `src/components/ui/OverflowMenu.tsx` (new) | WAI-ARIA menu button: icon-only "More actions" or labelled trigger (menu buttons like "New"); Enter/Space/ArrowDown/ArrowUp open, arrows/Home/End/typeahead, disabled skipped, Escape refocuses the trigger, Tab/outside click close; separators, headings as `role=group`, destructive items forced last in red, optional `confirm` dialog, link items. |
| `src/components/ui/PageHeader.tsx` | v2: `title`, `status` (outside the h1), `meta`, `primary` (accent-600), `secondary` (max 2, extras -> overflow + dev warning), `overflow`, `tabs` slot; `HeaderAction` supports `onClick`, `to`, `menu`. Under 768px secondaries fold into the overflow (menus become groups). A v2 header renders the registry trail inline until the shell provides `<BreadcrumbHost>`; v1 props (`subtitle`, `actions`, `breadcrumb`) unchanged for unmigrated pages. |
| `src/components/ui/Tabs.tsx` | Additive `idBase` prop so the panel can live outside `<Tabs>`; `aria-controls` only when a panel exists. |
| `src/components/ui/buttonStyles.ts` (new), `Button.tsx` | `buttonClass(variant)` extracted into `buttonStyles.ts` (links styled as buttons; a separate file keeps react-refresh lint clean); Button looks the same. |
| `src/hooks/useMediaQuery.ts` (new) | `useMediaQuery`, `useIsDesktop` (desktop when matchMedia is missing). |
| `src/routeTitles.ts` | Now derived from the registry (`titleKeyFor` same behaviour; `ROUTE_TITLES` kept). |
| i18n `nav.json` en/es | New `core` (breadcrumb, moreActions, upTo), `sections` (8), `crumbs` (52). `common.json` en/es: `app.pageTitles.runs`, `app.pageTitles.settings`. |
| `src/pages/Notebooks.tsx` | Example migration: BackButton removed, `meta` + `primary` (Plus icon); trail `Workspace > Project > Notebooks` from the registry. |

Not touched: `Layout.tsx`, `App.tsx`, `RouteEffects.tsx`, `state/uiPrefs.ts`, `config.ts` (brand is N1), auth/verify-email pages, NewExperiment/setup form.

## Design decisions

- `level: 'auto'` for workspace-scoped URLs that also serve the project level (Data, Models, Deployments and their children, Health/Drift, Approvals/Lineage) and for flat entity URLs (`/runs/*`, `/deployments/:id`). Project context comes from the path, then `?project=` (spec: Models `?project=`; applied uniformly), then entities. Links to workspace-scoped auto routes carry `?project=` at project level; flat entity URLs do not.
- Level roots (workspace crumb -> `/workspaces/:ws`, project crumb -> Overview, "Platform admin" -> `/admin/users`) are prepended automatically, so `parent` only describes the chain below. Matches the mockup trails (`Studio demo > Juice demo > Runs > Run #a1b2c3`).
- Section mapping follows spec 2.2/3: experiments and run sub-pages -> Runs (experiment parent = project Runs); wizard -> Pipelines ("Quick train wizard"); Notebooks/Analyses -> Overview; Monitoring/Drift -> Deployments ("Health"/"Drift"); all 11 old settings pages -> Settings with parent `workspace.settings`; use-cases -> Projects.
- Inline-trail fallback is gated on v2 props so the ~40 unmigrated `PageHeader` call sites (and their tests) render exactly as before.
- Last-project key `mlflow.nav-memory.v1:<userId>` stores ids only and deliberately sits outside the `pycaret.`/`pycaret-` prefixes that sign-out wipes (`state/session.ts`), otherwise "sign out, sign in" could never land on the last project. Owner may prefer wiping it on sign-out: rename the prefix to `pycaret.` and landing falls back to Projects after an explicit sign-out. The spec suggested `state/uiPrefs.ts`; a separate module was used because uiPrefs is device-level, while this memory is per user.
- Registry links to routes that only exist after N2 (`/projects/:p/runs`, `/workspaces/:ws/settings`) are intentional: nothing renders those crumbs until N1/N2 land.

## Notes for the next packages

- N1: wrap the whole shell in `<BreadcrumbHost>`, render `<Breadcrumbs />` in the top bar, the up-arrow from `parentCrumb(useBreadcrumbs())`, the nav from `navItemsFor(nav.level)` + `sectionHref`, active item = `item.section === nav.section`; call `useTrackLastProject()` once; post-login `landingPath(user.id)` (handle 403/404 with `forgetProject`). `nav:sections.*` labels exist in en/es.
- N2: keep `App.tsx` paths and `ROUTES` in sync; add each new path to the `matchRoute` table in `src/nav/resolve.test.ts`.
- Merge watch: `routeTitles.ts` was rewritten. If the verify-email agent added a route title there, move that line into `ROUTES` (level `public`) on merge. `common.json` pageTitles got two new keys (lines next to `run` and `workspaceSettings`).

## Verification

- Targeted: `vitest run src/nav src/components/ui src/components/RouteEffects.test.tsx src/pages/workspaces.i18n.test.tsx`: all green (resolve 32, lastProject 6, hooks 6, OverflowMenu 9, PageHeader v2 7, existing ui/layout/RouteEffects/workspaces i18n unchanged).
- `npm run typecheck`: clean. `npm run lint`: clean (0 warnings).
- Full suite (once): 970 passed, 1 failed in 117 files. The failure is pre-existing and unrelated: `src/pages/TrialDetail.tuneHistory.test.tsx` "uses dark-theme grid and text colours in dark mode" uses a synchronous `getByTestId` against the Plotly chunk that the perf merge (`270acc6e`, already in the base) made lazy. It fails the same way on its own. N0 does not touch TrialDetail or LazyPlot. Suggested fix (not done here): `await screen.findByTestId('colors')`.
- `npm run build`: OK (only the usual >500 kB chunk warning).

## Release-notes text (for the DX merge pass)

- `ADDED` — **Navigation core (N0).** One route registry (`src/nav/routes.ts`) declares every page's URL, nav level, nav section, page title, breadcrumb label and parent. `useNavContext()` resolves the workspace, project and entity of any URL (also the flat `/runs/*` and `/deployments/:id`), `useBreadcrumbs()` / `<Breadcrumbs />` build the trail from it, and `document.title` is derived from it. `PageHeader` gains `status`, `meta`, one `primary`, up to two `secondary` actions, an accessible `OverflowMenu` ("..." menu with keyboard support, destructive items last with a confirm dialog) and a tab slot with `useUrlTab()` (`?tab=`). A per-user last-project memory prepares the post-login landing. Notebooks is the first page on the new header.
