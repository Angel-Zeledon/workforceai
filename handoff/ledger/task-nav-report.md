# Task NAV — navigation audit + proposal (report)

Branch `feat/studio-v2-nav` (worktree `.worktrees/sv2-nav`), base `906dd58c`, commit `05f1cf69`.
No app code changed. Spec: `docs/superpowers/specs/2026-11-21-navigation-design.md`.
Mockup: `docs/superpowers/specs/assets/2026-11-21-navigation-mockup.html` (11 clickable screens, light/dark, 375px verified with no horizontal scroll).
Screens: `qa-shots/nav-audit-01..06-*.jpg` (current app, Spanish UI, seeded "Studio demo"/"Juice demo"), `nav-audit-07..09-*.jpg` (mockup dark, light, 3 x 375px).
Dev stack started for the audit: API 127.0.0.1:8021 and Vite :3020 (both from studio-v2); a static server on 127.0.0.1:3099 served the mockup.

## Top 10 problems (evidence)

1. No active nav item on project, pipeline, experiment, run and deployment pages: "Projects" is `exact`, and `/runs/*` and `/deployments/:id` are flat URLs (Layout.tsx 380-398; shots 03-05).
2. Breadcrumbs are hand-rolled: 19 pages build their own, 12 show only Back, 10 have none (RunResults among them). Trails skip levels (Run = "Workspaces / Run abc"; Pipeline editor = "Pipeline Studio / Pipeline A").
3. `BackButton` = `navigate(-1)` (history, not hierarchy), shown above the breadcrumb on 23 pages: two "back" controls.
4. 22 sidebar items (25 for superusers) in 5 groups organised by build phase. Automation and Workspace groups hold rarely used admin pages.
5. Two ways to train: the project CTA "New experiment" (wizard) vs the onboarding "Create a pipeline". Pipeline experiments leak into the UI as `pipeline-studio:Pipeline A` with "no runs" (shot 03).
6. One run has 6 URLs: detail, results, compare, model-card, forecast, trials. Detail and results are separate pages that link to each other.
7. Duplicated surfaces: data sources ×3 (workspace tab, project tab, /datasets, where the "Datasets" title sits over a "Data sources" section); monitoring ×3 (/monitoring, /drift, deployment tabs); templates ×3. Dashboard and Projects share the same title and breadcrumb (shots 01/02).
8. Context is hidden or lost. The workspace switcher sits top-right and there is no project switcher. On / and /account the sidebar drops to 2 items. API keys (account-scoped) is listed under Workspace. The logo aria-label says "PyCaret home".
9. Headers are overloaded: TrialDetail has 7-8 equal-weight buttons, Project 4, RegisteredModelDetail 9 on the page. The primary button colour varies between black and blue.
10. Orphan or deep-link-only pages: Notebooks and Analyses (project header only), TrialCompare (trial dialog only), Forecast (conditional button), dataset page, Experiment page, workspace Settings/Git/Lineage (sidebar or palette only).

## Proposal in brief

- Two levels with one rule: Workspace -> Project, and the sidebar shows the nav of the level named in the context switcher (a card under the logo).
- Project nav, 6 items in workflow order: Overview, Data, Pipelines, Runs, Models, Deployments.
- Workspace nav, 4 items: Projects, Data, Models, Deployments.
- Sidebar footer: Settings (one hub replacing 14 items), Help, and the user menu (Account, API keys, Platform admin).
- The breadcrumb sits in the top bar on every page and comes from one route registry, which also sets the active nav item by section.
- The Back button is removed; going up means the breadcrumb parent (an up-arrow on mobile).
- One header pattern: title, status and meta links; one blue primary action; at most 2 secondary actions; the rest in a "..." overflow menu; sub-views as URL tabs.
- Merges:
  - Run pages -> one run page with tabs.
  - Monitoring and Drift -> a Health tab on Deployments plus a Monitor tab on each deployment.
  - Approvals and Lineage -> tabs on Models.
  - Dashboard and Projects -> one page.
  - The wizard -> "Quick train wizard" in Pipelines > New (owner to confirm).
- Overview shows a stepper (data -> pipeline -> train -> compare -> deploy -> monitor) whose primary action is the next step. Every empty state names the next step.
- `AdvancedSection` hides rare options.
- Mobile: bottom tab bar (4 items + More sheet), a compact context chip, the up-arrow, and tables that scroll inside their card.
- Brand: "mlflow".

## Packages (detail in spec section 4)

Order: N0 first, then N1-N11 in parallel, N12 after N0+N1, N13 last.

| # | Package | Model |
|---|---|---|
| N0 | Nav core: route registry, useNavContext, useBreadcrumbs, PageHeader v2 + OverflowMenu | Opus |
| N1 | Shell: context switcher, 6/4 nav, footer, top-bar breadcrumb, mobile tab bar, palette, brand | Opus |
| N2 | Router: new routes + all redirects + routing test | Sonnet |
| N3 | Project Overview with FlowStepper and next-step CTA | Sonnet |
| N4a/N4b | Project Runs list (web) / `GET /projects/{id}/runs` (API) | Sonnet |
| N5 | Run page merge (RunDetail + RunResults + Compare + Forecast as tabs); start after the time-series work merges | Opus |
| N6 | Trial header diet + Model card tab | Sonnet |
| N7 | Deployments: Endpoints/Health tabs; detail tabs 6 -> 4 | Sonnet |
| N8 | Settings hub with sub-nav (11 pages become sections) | Sonnet |
| N9 | Models: Registry/Approvals/Lineage tabs, project filter | Sonnet |
| N10 | Merge WorkspaceHome + WorkspaceDetail | Sonnet |
| N11 | Account and Platform admin hubs | Sonnet |
| N12 | Header sweep A/B/C, then delete BackButton; batch C touches NewExperiment, so start it after the fold-groups merge | Sonnet/Haiku |
| N13 | Next-step empty states + AdvancedSection | Sonnet |

## Owner decisions needed

1. Keep the wizard as "Quick train wizard", or remove it?
2. Keep the `pipeline-studio` URL (proposed) or rename it to `pipelines`?
3. After login, land on the last project (proposed) or on Projects?
