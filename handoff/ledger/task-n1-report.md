# N1 — Shell (navigation redesign) — report

Branch `feat/studio-v2-n1` (worktree `.worktrees/sv2-n1`), base `81b14a7f`. Commits: `1836873d` (brand), `ecf54ab5` (shell), `988b5866` (palette helpers + index.html brand), `ca0acf64` (browser-pass polish).

## What changed

- **Sidebar** (`components/Layout.tsx`, rewritten): brand = `BrandMark` (`lockup` expanded, `mark` on the
  collapsed rail), link to the last project (`workspaceLandingPath` / `landingPath`), aria-label "mlflow home".
  Context switcher under the brand, then the nav of the level from `navItemsFor(level)` (6 project /
  4 workspace items), hrefs from `sectionHref` (workspace-scoped sections keep `?project=`), active item =
  registry `section` (`aria-current="page"`; flat `/runs/:id` and `/deployments/:id` highlight correctly).
  Footer: Settings (`SETTINGS_NAV`, active on every settings page), Help (`${SITE_URL}/docs`, new tab), user menu
  (Account, API keys, Platform admin for superusers, theme, language, sign out, visit site, legal links).
  Collapse toggle moved next to the logo (still `Collapse sidebar` / `Expand sidebar`, same persistence and
  <1280px default). Off-level pages (`/`, `/account*`, `/admin*`) keep the last workspace's nav in view (only if
  that workspace is still in the list). While a flat URL's run/deployment loads, the nav shows a skeleton.
  Old grouped nav, top-right workspace switcher and the mobile drawer are gone.
- **Context switcher** (`components/ContextSwitcher.tsx`, new): card (sidebar) / rail (avatar) / chip (mobile
  top bar). Popover: "Projects in {ws}" (check + `aria-current` on the current one), All projects, New project,
  Workspaces (each goes to `workspaceLandingPath`), All workspaces (`/`). Escape closes and refocuses, outside
  click closes.
- **Top bar** (52px): `<Breadcrumbs />` inside `<BreadcrumbHost>` (v2 PageHeaders stop rendering their own
  trail), search button (Ctrl K) and a light/dark toggle. Under md: up-arrow to `parentCrumb()`
  ("Up to …"), compact context chip, current-page crumb, search icon, theme toggle.
- **Mobile** (`components/MobileTabBar.tsx`, new): 64px bottom bar under md. Project: Overview, Data,
  Pipelines, Runs, More (Models, Deployments, Settings). Workspace: Projects, Data, Models, Deployments, More
  (Settings). The More sheet (dialog, focus trap, Escape/backdrop/navigation close, body scroll lock) also holds
  Account, API keys, Platform admin, Help, language and Sign out (the sidebar user menu is not reachable on
  mobile). Main gets bottom padding for the bar.
- **Command palette**: entries built from the registry (`components/CommandPalette.helpers.ts`,
  `buildCommands`): nav items of the level + Settings, then every page reachable with the ids in hand
  (project pages, workspace pages and Settings sections with their parent as hint, account, platform admin for
  superusers), then the other projects of the workspace (lazy `['projects', wsId]` query while open). Props are
  now `level / wsId / projectId / workspaceName / projectName` (all optional; level derived when omitted).
- **Last-project landing**: `useLandingRedirect` in the shell. Entering the app on `/` (after sign-in through
  GuestOnly/Login, reload, bookmark) checks the last project with `projectsApi.get`: opens it if it loads; on
  403/404 `forgetProject` and fall back to the last workspace's Projects page (if still in the workspace list),
  else the only workspace, else stay on the list. Only the first render of the shell redirects, so "All
  workspaces" inside the app shows the list. `useTrackLastProject()` mounted once in the shell. No change to
  Login.tsx was needed.
- **Brand**: `APP_NAME` default `mlflow` (`config.ts`).
- **i18n** (`nav.json` en/es): new `sidebarLabel`, `tabBar`, `more`, `help`, `searchShortcut`, `theme.*`,
  `context.*`, `palette.project`, `userMenu.apiKeys/platformAdmin`; `home` = "{{app}} home". Removed the unused
  `groups`, `workspaceSwitcher`, drawer keys and all `items.*` except `items.workspaces` (still used by
  un-migrated pages: ApiKeysScreen, ExperimentDetail, LLMSettings, ModelCard, NewExperiment,
  PipelineStudioList, RunDetail, TrialDetail, UsagePlan). `common.json` `commandPalette.commands.*` are now
  unused (not my file; N12/cleanup can drop them).

## Files

In set: `components/Layout.tsx`, `components/ContextSwitcher.tsx` (new), `components/MobileTabBar.tsx` (new),
`components/CommandPalette.tsx`, `components/CommandPalette.helpers.ts` (new; split out for react-refresh lint),
`i18n/locales/{en,es}/nav.json`, `config.ts`, tests `Layout.test.tsx` (rewritten, 26 tests),
`Layout.a11y.test.tsx`, `Layout.i18n.test.tsx`, `CommandPalette.test.tsx` (+ buildCommands cases).

**Outside the file set (minimal):**
- `components/RouteEffects.test.tsx` — expected brand string `mlflow.es Studio` -> `mlflow` (broken by APP_NAME).
- `components/sharedUi.i18n.test.tsx` — palette expectations follow the registry entries; mock gains `projectsApi`.
- `apps/web/index.html` — static `<title>`/meta/noscript brand `mlflow.es Studio` -> `mlflow`.
- `components/AIAdvisorWidget.tsx` — floating AI button `bottom-[84px] md:bottom-5` so it does not cover the
  mobile "More" tab.

## Verification

- vitest (single fork, one file per run — the shared junctioned node_modules leaks RTL cleanup across files in
  one fork): Layout.test 26/26, Layout.a11y 4/4, Layout.i18n 2/2, CommandPalette 8/8 (+ re-run after the hint
  fix, see below), RouteEffects 14/14, sharedUi.i18n 8/8.
- `npm run typecheck` clean; `npm run lint` clean after moving `buildCommands` to `CommandPalette.helpers.ts`
  (eslint re-run on the touched files); `npm run build` OK (twice).
- Browser pass (production build via `vite preview` on :3031 -> API :8021; the Vite dev server froze the tab
  because of the junctioned node_modules, fonts outside `server.fs.allow`): 1440 light/dark and 375 light/dark
  (375 via a same-origin 375x812 iframe — the Chrome window would not shrink). Checked: landing after sign-in
  (one workspace, no memory -> Projects), project nav + active pill, flat `/runs/:id` -> project level with Runs
  active and trail `Studio demo > Juice demo > Runs > Run #4fccf6`, context switcher, user menu, collapsed rail,
  palette, mobile tab bar, More sheet, mobile chip popover, up-arrow "Up to Runs", no horizontal scroll at 375.
  Shots: `qa-shots/n1-1440-light-project-overview.png`, `n1-1440-light-context-switcher.png`,
  `n1-1440-dark-pipelines-user-menu.png`, `n1-1440-dark-command-palette.png`, `n1-1440-dark-collapsed-rail.png`,
  `n1-1440-light-run-flat-url.png`, `n1-375-light-project-tabbar.png`, `n1-375-light-more-sheet.png`,
  `n1-375-dark-context-chip.png`, `n1-375-dark-run-up-arrow.png`. (The cookie notice was hidden via CSS for the
  shots, not accepted.)
- After the shots: palette Settings hint shows the workspace (not the project), palette footer shows "Ctrl K"
  from i18n, mobile chip max width 150 -> 128px (more room for the page title). Covered by the CommandPalette
  test re-run; not re-screenshotted.

## Environment notes

- The API on :8021 was down; I started it from studio-v2 with `.venv/Scripts/pycaret-server.exe serve` and
  `PYCARET_DATABASE_URL=sqlite:///./.local-dev.db` (left running; a first start via `uv run` hit an `idna`
  mismatch after a concurrent venv change and returned 500 on `/auth/me` until restarted).
- `apps/web/node_modules` in sv2-n1 is a junction to studio-v2's (not committed).

## Open questions / follow-ups for other packages

- **N10**: the switcher's "New project" links to `/workspaces/:ws?new=project`; WorkspaceDetail should open its
  New project dialog on that param.
- **N2**: Settings links to `/workspaces/:ws/settings` and Runs to `/projects/:p/runs` per the registry; both 404
  until N2's routes land.
- Pages not yet migrated (N12) still render their own Back button + inline trail under the top-bar trail.
- Mobile cookie notice (CookieNotice.tsx) sits over the tab bar until dismissed; its spacer adds 57px of page
  scroll. Not touched.
