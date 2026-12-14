# Navigation and information architecture — audit and redesign

*Written 2026-11-21 on `feat/studio-v2-nav` (base `906dd58c`). Audit + proposal
only; no app code changed. Interactive mockup:
`docs/superpowers/specs/assets/2026-11-21-navigation-mockup.html` (open in a
browser; light/dark toggle top right; resize under 768px for mobile). The
visual language of `2026-11-11-studio-v2-mockup.html` stays binding — this spec
fixes the **structure**, not the look.*

## Owner complaint

> "The screen flow feels very confusing. Most of the time I don't know which
> page I'm on, how to get to other places through the normal flow of the app,
> and it's full of options."

Goal: the user always knows **where they are** (one breadcrumb, one active nav
item, one title), **how to go up** (hierarchy, not browser history) and **what
to do next** (data -> pipeline -> train -> compare -> deploy -> monitor).

---

## 1. Audit

Method: read `apps/web/src/App.tsx`, `components/Layout.tsx`,
`components/ui/PageHeader.tsx`, `components/BackButton.tsx`,
`components/CommandPalette.tsx`, `routeTitles.ts` and the header/breadcrumb of
every authenticated page (50 routes); grepped every inbound link per route; ran the app
(API :8021, web :3020, seeded workspace "Studio demo" / project "Juice demo")
and captured screens to the ledger `qa-shots/nav-audit-0[1-6]-*.jpg`.

### 1.1 Current sitemap (as built)

```
/                                   Workspaces (list)
/workspaces/:id                     Workspace = "Projects" tab + "Data sources" tab
/workspaces/:ws/home                Workspace "Dashboard" (same title + crumb as above)
  /projects/:p                      Project: tabs Experiments | Data sources | Members
                                    header: Analyses, Notebooks, Pipeline Studio, New experiment
    /experiments/new                Wizard (919 lines)          <- primary CTA on project
    /experiments/:e                 Experiment: Runs | Setup | Comments
    /pipeline-studio                Pipeline list (+ pipeline templates)
    /pipeline-studio/:spec          Pipeline editor              <- onboarding says "start here"
    /notebooks  /analyses           only via project header buttons
/runs/:id                           Run "detail" (status, log, comments)      flat URL
/runs/:id/results                   Run "results" (leaderboard, deploy tab)   no breadcrumb
/runs/:id/trials/:t                 Trial (model candidate), 7-8 header actions
/runs/:id/compare  /model-card  /forecast
/workspaces/:ws/datasets            "Datasets" page whose section is "Data sources"
/workspaces/:ws/datasets/:ds  /profile
/workspaces/:ws/models  /models/:id
/workspaces/:ws/deployments   /deployments/:id (flat; 6 tabs incl. Drift, Retraining)
/workspaces/:ws/monitoring  /drift          two more monitoring surfaces
/workspaces/:ws/{use-cases,templates,schedules,webhooks,approvals,lineage,git}
/workspaces/:ws/{members,billing,connections,secrets,llm,admin,admin/integrations}
/account  /account/api-keys  /admin/{users,audit,queues}
```

Sidebar (Layout.tsx `buildNavGroups`): 5 collapsible groups — Build (4),
Models (4), Automation (6), Workspace (8), Admin (3) = **22 items for a normal
user, 25 for a superuser**. There is no project level in the sidebar at all.

### 1.2 Top problems (evidence)

1. **No active nav state on the core pages.** "Projects" is `exact` on
   `/workspaces/:ws`, so nothing is highlighted on any project page, pipeline
   list/editor, experiment, notebook or analysis page. `/runs/*` and
   `/deployments/:id` are flat URLs, so no item is active there either
   (`Layout.tsx` 380-398; screenshots `nav-audit-03`, `-04`, `-05`). The pages
   where users spend most time have no "you are here".
2. **Breadcrumbs are hand-rolled per page and inconsistent.** 19 pages build
   their own trail; 12 show only a Back button instead (Analyses,
   Approvals, Connections, Datasets, GitRepositories, Lineage, Monitoring,
   Notebooks, QueueAdmin, RegisteredModels, RegisteredModelDetail, Secrets);
   10 have none (RunResults, Schedules, Webhooks, AdminWorkspace,
   AdminIntegrations, ExperimentTemplates, UseCaseTemplates, ...). Trails skip levels: RunDetail = "Workspaces / Run
   abc" (no workspace, project, pipeline); Pipeline editor = "Pipeline Studio /
   Pipeline A" (no workspace, project) (`nav-audit-05`).
3. **"Back" follows browser history, not the hierarchy.** `BackButton` calls
   `navigate(-1)` whenever `history.length > 1` (always true in practice), and
   23 pages render it *above* a breadcrumb — two competing "back" controls
   that go to different places after a palette jump or deep link.
4. **Too many top-level destinations, grouped by implementation phase.** 22-25
   sidebar items in 5 groups ("Automation" = Schedules, Templates, Webhooks,
   Approvals, Lineage, Git; "Workspace" = 8 settings pages). Rarely-used admin
   pages sit at the same level as the core flow.
5. **Two parallel ways to train.** Project primary CTA is "New experiment"
   (wizard) while the Get-started checklist and owner flow say "Create a
   pipeline" (Pipeline Studio). Pipelines create backing experiments that leak
   into the UI as `pipeline-studio:Pipeline A` with "no runs"
   (`nav-audit-03`; `GetStartedChecklist.tsx` 89-113).
6. **One run, six URLs.** `/runs/:id`, `/results`, `/compare`, `/model-card`,
   `/forecast`, `/trials/:t`. Run "detail" and "results" are separate pages
   that link to each other ("Run log" / "Results" tab); Compare is reachable
   only from a dialog on the trial page; Model card only from a button on the
   run detail.
7. **The same thing in several places.** Data sources: workspace tab, project
   tab (workspace-scoped content), and `/datasets` page — whose title
   "Datasets" sits over a section titled "Data sources" (`nav-audit-06`).
   Monitoring: `/monitoring`, `/drift`, and Drift + Retraining tabs inside
   each deployment. Templates: "Use cases", "Templates" and pipeline templates
   inside Pipeline Studio. Workspace home: "Dashboard" and "Projects" share the
   same title and breadcrumb (`nav-audit-01` vs `-02`).
8. **Context is invisible or lost.** The workspace switcher sits top-right,
   away from the nav it changes; project has no switcher at all. On `/`,
   `/account*` and `/admin*` the sidebar collapses to "Workspaces" + "API keys"
   (API keys is account-scoped but listed under "Workspace"). Logo goes to the
   workspace list; its aria-label still says "PyCaret home" while
   `APP_NAME` is "mymlflow.com Studio".
9. **Headers overloaded with equal-weight actions.** TrialDetail: Export card,
   Event log, Compare, Tune, Ensemble, Download, Withdraw/Promote (7-8
   buttons); Project: 4 buttons; RegisteredModelDetail: 9 buttons on page.
   Primary colour is inconsistent (black "New project"/"New experiment", blue
   "New pipeline"/"Add data").
10. **Orphans and deep-link-only pages.** Notebooks and Analyses: only from
    project header buttons. TrialCompare: only from the trial page's compare
    dialog. Forecast workbench: only from a conditional run button. Dataset
    page `/datasets/:ds`: only from `DataSourcesSection`. Experiment page: only
    from the project Experiments tab and a trial lineage line. Workspace
    "Settings" (`/admin`), Git, Lineage: sidebar or palette only.

Also: empty states don't point to the next step (project empty state offers
only "New experiment"); mobile drawer repeats all 22 items with no context.

---

## 2. Proposal

### 2.1 Principles

1. **Two levels, one rule.** Workspace -> Project. The sidebar always shows the
   nav of the level named in the context switcher.
2. **Six labeled items maximum** in the project nav, in workflow order.
3. **Every page = one header pattern**, breadcrumb generated from one route
   registry; no page builds its own trail.
4. **Up, not back.** The only "back" affordance is the breadcrumb parent (and
   on mobile, an up-arrow to that parent).
5. **One primary action per page**; at most two secondary; everything else in
   a "..." overflow menu.
6. **Sub-views are tabs in the URL**, not sibling pages.
7. **Every empty state names the next step** of
   data -> pipeline -> train -> compare -> deploy -> monitor.

### 2.2 Information architecture

```
Workspace "Studio demo"                       (switcher: Workspace)
  Projects        workspace landing page (merged Dashboard + Projects)
  Data            all datasets of the workspace
  Models          all registered models (all projects)
  Deployments     all endpoints (all projects) - tabs Endpoints | Health
  Settings        (sidebar footer) hub with sub-nav

Project "Juice demo"                          (switcher: Studio demo / Juice demo)
  Overview        workflow stepper + next step + recent runs/pipelines
  Data            workspace datasets, "used in this project" first
  Pipelines       list -> editor (Data | Transforms | Algorithms | Results)
  Runs            all runs of the project -> run (Leaderboard | Compare | Log |
                  Comments | Forecast*) -> model candidate (trial)
  Models          registry filtered to project - tabs Registry | Approvals | Lineage
  Deployments     filtered to project -> deployment (Overview | Test | Monitor | Versions)

User menu (footer avatar): Account, API keys, Theme, Language, Platform admin*, Sign out
```

`*` conditional. "Experiments" disappear as a navigation level: a run belongs
to a pipeline (or, for wizard runs, its experiment); the run header links to
its source. The experiment page stays reachable from that link.

### 2.3 Shell

- **Sidebar (232px, collapsible to the 56px rail):** brand "mlflow"; **context
  switcher** card directly under it (avatar, workspace name small, project
  name bold, up-down chevron). Popover: projects of this workspace (check on
  current), "All projects", "New project", then "Workspace: Studio demo -
  Switch". Then the 4 or 6 nav items, labeled, lucide icons, one active pill
  (`aria-current="page"`). Footer: Settings, Help, user avatar.
- **Top bar (52px):** the breadcrumb, always in the same spot on every page;
  search (Ctrl K); theme toggle. No workspace switcher here any more.
- **Last project memory:** opening a workspace goes to the last project's
  Overview (stored in `uiPrefs`), falling back to Projects. Logo -> same.
- **Active item resolution** is by *section*, not URL prefix: every route in
  the registry declares its section (`/runs/:id` -> Runs; `/deployments/:id`
  -> Deployments), so flat URLs highlight correctly.

### 2.4 Page header pattern (every page)

```
[breadcrumb in top bar]  Studio demo > Juice demo > Runs > Run #a1b2c3
Title  [status pill]                       [Secondary] [Secondary] [PRIMARY] [...]
meta line (links to parent objects: pipeline, model, run)
[Tab | Tab | Tab]           <- optional, synced to ?tab= or a path segment
```

- `PageHeader` gains `primary`, `secondary` (max 2), `overflow` (items), and
  reads the breadcrumb from the registry (`useBreadcrumbs()`); pages no longer
  pass `breadcrumb`. `BackButton` is deleted.
- Primary is always `accent-600` blue. Destructive actions live only in the
  overflow, at the bottom, in red, with a confirm dialog.
- Under 768px secondary buttons fold into the overflow; primary stays.
- Examples (mockup): Overview -> primary = the next workflow step ("Deploy
  best model"); Pipeline -> "Train N algorithms"; Run -> "Deploy best model";
  Deployment -> "Test endpoint"; TrialDetail -> primary "Register" (or
  "Deploy" when registered), secondary "Compare", "Improve" menu (Tune,
  Ensemble), overflow: Download, Model card export, Event log, Withdraw.

### 2.5 Progressive disclosure

- An `AdvancedSection` primitive ("Advanced parameters (N)" disclosure, closed
  by default, remembers state per form) used in: algorithm params (already in
  the approved mockup), experiment setup (fold groups, CV, imbalance), deploy
  config, connection forms, LLM settings.
- Rare actions move into overflow menus (above). Rare pages move into
  Settings tabs or become tabs of the object they belong to (Approvals,
  Lineage -> Models; Monitoring, Drift, Retraining -> Deployment Monitor tab;
  Schedules -> Settings > Automation; Git, Webhooks, LLM -> Settings >
  Integrations).
- Blend/Stack: one "Combine..." button under the leaderboard, not two.

### 2.6 Empty states = next step

| Page empty | Message | Action |
|---|---|---|
| Projects | Create your first project | New project / Start from a use case |
| Overview (new project) | Stepper with "Data" as next | Add data |
| Data | Upload a file or connect a database | Add data / Browse samples |
| Pipelines | Build a pipeline from your data | New pipeline |
| Runs | Train a pipeline to see results here | Open pipelines |
| Models | Register the best model of a run | Open runs |
| Deployments | Deploy a registered model | Open models |
| Deployment Monitor (no traffic) | Send a test prediction | Test endpoint |

A non-empty page whose next step is pending shows one dashed "Next step"
banner at the bottom (mockup Data screen), never more than one.

### 2.7 Mobile (375px)

- Sidebar hidden. Top bar: up-arrow to the breadcrumb parent, compact context
  switcher ("Juice demo" chip opens the same popover), current page title,
  theme/search.
- **Bottom tab bar** (64px): project level = Overview, Data, Pipelines, Runs,
  More; More opens a sheet with Models, Deployments, Settings. Workspace level
  = Projects, Data, Models, Deployments, More (Settings).
- Tables scroll inside their card (no page horizontal scroll); tabs scroll
  horizontally; header secondary actions fold into overflow.

### 2.8 Naming and copy

- Brand: "mlflow" (sidebar, title suffix `· mlflow`, logo aria-label
  "mlflow home"). `APP_NAME` default becomes `mlflow`.
- One word per concept: **Data** (nav) / **dataset** (object) — drop "data
  source" in UI copy; **Pipeline**; **Run**; **Model** (registered) and
  **model candidate** for a trial in a run; **Deployment** / **endpoint**.
- Hide the `pipeline-studio:` prefix wherever an experiment name is shown.

---

## 3. Route mapping

New routes are kept close to today's to limit churn; old URLs redirect
(`<Navigate replace>`), so bookmarks and e-mails keep working.

| Current route | New location | Status | Reached from |
|---|---|---|---|
| `/` | Workspaces list (`/workspaces`) | kept, demoted | Switcher > Switch workspace; post-login only if no last workspace |
| `/workspaces/:id` | Workspace > **Projects** | merged with `/home` | Switcher "All projects", breadcrumb workspace crumb, logo when no last project |
| `/workspaces/:ws/home` | -> `/workspaces/:ws` | redirect | - |
| `/workspaces/:ws/projects/:p` | Project > **Overview** | redesigned | Switcher, Projects card, breadcrumb project crumb |
| `.../experiments/new` | Pipelines > New > "Quick train wizard" | kept, demoted | Pipelines New menu, Runs empty state |
| `.../experiments/:e` | child of Runs ("Source" of a run) | kept, no nav item | Run meta line link |
| `.../pipeline-studio` | Project > **Pipelines** | kept | Nav, Overview card |
| `.../pipeline-studio/:spec` | Pipelines > pipeline | kept | Pipelines list, Overview, run meta line |
| `.../notebooks` | Overview overflow > Tools | kept | Overview "..." menu, palette |
| `.../analyses` | Overview overflow > Tools; Data overflow | kept | same |
| new `.../projects/:p/runs` | Project > **Runs** | new | Nav, Overview "All runs" |
| `/runs/:id` | Runs > run, tab per state (Leaderboard when done, Log while running) | merged page | Runs list, training overlay, Overview |
| `/runs/:id/results` | -> `/runs/:id?tab=leaderboard` | redirect | - |
| `/runs/:id/compare` | run tab "Compare" | becomes tab | Leaderboard "Compare selected" |
| `/runs/:id/forecast` | run tab "Forecast" (time series only) | becomes tab | run tabs |
| `/runs/:id/model-card` | model candidate page tab "Model card" | redirect via best trial | run overflow "Model card" |
| `/runs/:id/trials/:t` | Runs > run > model candidate | kept | Leaderboard row |
| `/workspaces/:ws/datasets` | **Data** (both levels) | kept | Nav |
| `/workspaces/:ws/datasets/:ds` | Data > dataset (tabs Overview, Profile, Versions) | kept | Data list |
| `.../datasets/:ds/profile` | dataset tab "Profile" | becomes tab | dataset tabs |
| `/workspaces/:ws/models` | **Models** tab Registry (`?project=` at project level) | kept | Nav |
| `/workspaces/:ws/models/:id` | Models > model | kept | Models list, deployment meta |
| `/workspaces/:ws/approvals` | Models tab "Approvals" | becomes tab, redirect | Models tabs (badge count) |
| `/workspaces/:ws/lineage` | Models tab "Lineage" | becomes tab, redirect | Models tabs |
| `/workspaces/:ws/deployments` | **Deployments** tab Endpoints | kept | Nav |
| `/deployments/:id` | Deployments > deployment (Overview, Test, Monitor, Versions) | kept, 6 tabs -> 4 | Deployments list, model page |
| `/workspaces/:ws/monitoring` | Deployments tab "Health" | merged, redirect | Deployments tabs |
| `/workspaces/:ws/drift` | Deployments tab "Health" | merged, redirect | Deployments tabs, deployment Monitor tab |
| `/workspaces/:ws/admin` | Settings > General (`/workspaces/:ws/settings`) | moved, redirect | Sidebar footer Settings |
| `/workspaces/:ws/members` | Settings > Members | moved, redirect | Settings |
| `/workspaces/:ws/billing` | Settings > Usage & plan | moved, redirect | Settings, plan-limit notices |
| `/workspaces/:ws/connections` | Settings > Connections & secrets | moved, redirect | Settings, Data overflow |
| `/workspaces/:ws/secrets` | Settings > Connections & secrets | merged, redirect | Settings |
| `/workspaces/:ws/llm` | Settings > Integrations (AI assistant) | moved, redirect | Settings, AI widget link |
| `/workspaces/:ws/admin/integrations` | Settings > Integrations | moved, redirect | Settings |
| `/workspaces/:ws/webhooks` | Settings > Integrations (Webhooks) | moved, redirect | Settings |
| `/workspaces/:ws/git` | Settings > Integrations (Git) | moved, redirect | Settings |
| `/workspaces/:ws/schedules` | Settings > Automation | moved, redirect | Settings, Runs tab "Schedules" link |
| `/workspaces/:ws/templates` | Settings > Templates; Pipelines New > From a template | moved, redirect | Pipelines New menu |
| `/workspaces/:ws/use-cases` | full-page gallery "Start from a use case" (no nav item) | kept | Projects header, Pipelines New menu |
| `/account` | Account (tabs Profile, API keys) | kept | User menu |
| `/account/api-keys` | Account tab "API keys" | becomes tab | User menu |
| `/admin/users`, `/admin/audit`, `/admin/queues` | Platform admin (tabs) | kept, out of sidebar | User menu "Platform admin" (superuser) |
| `/setup`, `/login`, `/signup`, `/forgot-password`, `/reset-password`, `/legal/*` | unchanged | - | - |

Result: sidebar 22-25 items -> **6** (project) / **4** (workspace) + Settings.

---

## 4. Implementation plan (parallel packages)

Ordering: **N0 first** (contract everyone codes against). Then N1-N11 in
parallel in separate worktrees (file sets are disjoint). N12 (sweep) after N1
and N2. N13 last. Conflict watch: other agents are editing auth/e-mail pages
(untouched here), the fold-groups field (`NewExperiment`, `ExperimentConfigForm`,
`DynamicForm` — only N12 batch C touches `NewExperiment` header, schedule it
after that merge) and time-series bits (`ForecastWorkbench`, `RunResults` —
N5 must start after those merge).

| # | Package | Files | Size | Model |
|---|---|---|---|---|
| N0 | **Nav core.** `src/nav/routes.ts` registry (pattern, section, level, parent, title key, crumb resolver); `useNavContext()` (ws, project, entity chain from params + run/deployment/model fetch, last-project memory in `state/uiPrefs.ts`); `useBreadcrumbs()`; `PageHeader` v2 (`primary`, `secondary`, `overflow`, auto breadcrumb) + `OverflowMenu`; `routeTitles.ts` derived from registry; tests | `src/nav/*` (new), `components/ui/PageHeader.tsx`, `components/ui/OverflowMenu.tsx` (new), `routeTitles.ts`, `components/RouteEffects.tsx`, `state/uiPrefs.ts` | L | **Opus** |
| N1 | **Shell.** Sidebar with context switcher, 6/4 nav by level, footer (Settings, Help, user menu with Account/API keys/Admin), breadcrumb in top bar, mobile bottom tab bar + More sheet + up-arrow; command palette entries from registry; nav i18n en/es; brand "mlflow" | `components/Layout.tsx`, `components/ContextSwitcher.tsx` (new), `components/MobileTabBar.tsx` (new), `components/CommandPalette.tsx`, `i18n/locales/*/nav.json`, `config.ts`, Layout tests | L | **Opus** |
| N2 | **Router + redirects.** New routes (project Runs, settings hub, admin hub, account tabs), `<Navigate replace>` for every redirect in section 3, `App.routing.test.tsx` | `App.tsx`, `App.routing.test.tsx` | M | Sonnet |
| N3 | **Project Overview.** Workflow stepper (`FlowStepper`) computing step state from API counts, next-step primary action, recent runs/pipelines cards, Tools overflow; removes Experiments/Data/Members tabs (members -> overflow dialog) | `pages/ProjectDetail.tsx`, `components/FlowStepper.tsx` (new), `GetStartedChecklist.tsx` (reuse logic), `i18n/*/workspaces.json` | M | Sonnet |
| N4a | **Runs list (web).** `pages/ProjectRuns.tsx`: table of runs across the project's experiments (client fan-out first) | `pages/ProjectRuns.tsx` (new), `api/endpoints.ts` (one fn) | S | Sonnet |
| N4b | **Runs list (API).** `GET /projects/{id}/runs` (paginated, includes pipeline name, best model, primary metric); N4a switches to it | `services/api/pycaret_server/api/runs.py`, schemas, test | S | Sonnet |
| N5 | **Run page merge.** One `/runs/:id` page with tabs Leaderboard / Compare / Log / Comments / Forecast; RunResults + TrialCompare + Forecast bodies become tab panels; header per 2.4 | `pages/RunDetail.tsx`, `RunResults.tsx`, `TrialCompare.tsx`, `ForecastWorkbench.tsx`, their tests | L | **Opus** |
| N6 | **Model candidate (trial) header diet.** 8 actions -> primary + 1 secondary + Improve menu + overflow; Model card as a tab | `pages/TrialDetail.tsx` (header block only), `pages/ModelCard.tsx` | M | Sonnet |
| N7 | **Deployments.** List tabs Endpoints / Health (Monitoring + Drift bodies as components); detail tabs 6 -> 4 (Monitor = drift + alerts + retraining) | `pages/Deployments.tsx`, `Monitoring.tsx`, `DriftDashboard.tsx`, `DeploymentDetail.tsx`, `components/deploy/*`, `components/monitoring/*` | M | Sonnet |
| N8 | **Settings hub.** `WorkspaceSettings.tsx` shell with sub-nav (General, Members, Usage & plan, Connections & secrets, Integrations, Automation, Templates); existing pages become sections (drop their own headers/breadcrumbs) | `pages/WorkspaceSettings.tsx` (new), `AdminWorkspace`, `WorkspaceMembers`, `UsagePlan`, `Connections`, `Secrets`, `LLMSettings`, `AdminIntegrations`, `Webhooks`, `GitRepositories`, `Schedules`, `ExperimentTemplates` | M | Sonnet |
| N9 | **Models section.** Tabs Registry / Approvals / Lineage, `?project=` filter + "Show all projects"; model detail header per 2.4 | `pages/RegisteredModels.tsx`, `RegisteredModelDetail.tsx`, `Approvals.tsx`, `Lineage.tsx` | M | Sonnet |
| N10 | **Workspace Projects page.** Merge WorkspaceHome + WorkspaceDetail (project cards with next step, getting started for new workspaces) | `pages/WorkspaceDetail.tsx`, `WorkspaceHome.tsx` | S | Sonnet |
| N11 | **Account + Platform admin hubs.** Account tabs (Profile, API keys); Admin tabs (Users, Audit, Queues) | `pages/AccountSettings.tsx`, `ApiKeysScreen.tsx`, `AdminUsers.tsx`, `AuditLogViewer.tsx`, `QueueAdmin.tsx` | S | Sonnet |
| N12 | **Header sweep** (after N0+N1). Remove hand-rolled breadcrumbs + `BackButton`, adopt PageHeader v2. Batch A: `Datasets`, `AllDatasets`, `DataProfile` (+ dataset tabs). Batch B: `PipelineStudioList`, `PipelineStudio` (New menu, hide `pipeline-studio:` prefix). Batch C: `ExperimentDetail`, `NewExperiment`, `Notebooks`, `Analyses`, `UseCaseTemplates`, `Workspaces`. Then delete `components/BackButton.tsx` | as listed | 3 x S | Sonnet (Haiku ok for C) |
| N13 | **Empty states + progressive disclosure.** `EmptyState` gains `nextStep`; table in 2.6; `AdvancedSection` primitive applied to setup / deploy / connection / LLM forms | `components/ui/EmptyState.tsx`, `components/ui/AdvancedSection.tsx` (new), call sites | M | Sonnet |

Verification per package: `cd apps/web && npm run typecheck && npm run lint &&
npm test -- <touched tests> && npm run build`; N1/N5 also get a browser pass
at 1440px and 375px in light and dark.

## 5. Decisions for the owner

1. **Keep the "New experiment" wizard?** Proposal: keep it as "Quick train
   wizard" inside Pipelines > New (secondary), with Pipeline Studio as the one
   primary way to train. Alternative: remove it.
2. **URL rename** `pipeline-studio` -> `pipelines`? Proposal: not now (redirect
   cost, no user value); labels change only.
3. **Last project memory** as the post-login landing (vs always the Projects
   page). Proposal: last project.

## Revision 2026-11-22: stable sidebar

Owner feedback (repeated): the menu changed its items when the user changed
screens (4 workspace items vs 6 project items), so people did not know where
they were. This revision supersedes the per-level nav of section 2.2/2.3.

- **One fixed list, every screen**: Projects, Overview, Data, Pipelines, Runs,
  Models, Deployments (same order, same icons), plus the footer Settings, Help,
  Learning and the user menu. `MAIN_NAV` in `src/nav/routes.ts` is the only
  list; `navItemsFor(level)` returns it for workspace and project levels.
- **Targets change, items do not** (`src/nav/stableNav.ts`):
  - With a project open, items link to that project's sections (Data, Models
    and Deployments to the workspace pages filtered with `?project=`).
  - Without a project (workspace pages, account, workspace list), the target
    is the last-used project of the workspace (nav memory).
  - With no remembered project: Overview, Pipelines and Runs open the project
    picker (the context switcher menu); Data, Models and Deployments open their
    workspace-level page unfiltered, which keeps working with the project filter.
  - Projects always goes to the workspace's project list. With no workspace,
    every item goes to the workspace list.
- **Active item** always follows the route registry section of the current page.
- **Context switcher** reads "Workspace" over "Project", or "Choose a project"
  when no project is selected ("Choose a workspace" with no workspace).
- **Mobile tab bar** is a fixed set: Overview, Data, Runs, Deployments, More.
  More holds Projects, Pipelines, Models, Settings and the account links.
- Command palette keeps listing the nav of the current context; items without a
  target (project-only items without a project) are skipped there.
