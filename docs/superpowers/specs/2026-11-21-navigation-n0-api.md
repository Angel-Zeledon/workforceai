# Navigation core (N0) — usage guide

*For packages N1-N13 of `2026-11-21-navigation-design.md`. Everything here
lives in `apps/web/src/nav/*`, `components/ui/PageHeader.tsx` and
`components/ui/OverflowMenu.tsx`. Example migration: `pages/Notebooks.tsx`.*

## Rules (read first)

1. **Every page is in the registry** (`src/nav/routes.ts`). No page builds a
   breadcrumb, and no page renders `BackButton`.
2. **Header = `PageHeader` v2**: `title`, optional `status`, `meta`, **one**
   `primary`, at most **two** `secondary`, the rest in `overflow`, optional
   `tabs`. Do not pass `breadcrumb`, `actions` or `subtitle` (v1 props, kept
   only until N12 finishes).
3. **Destructive actions only in `overflow`**, with `destructive: true` and a
   `confirm`. The menu puts them last, in red.
4. **Sub-views are URL tabs** (`useUrlTab`), not sibling pages.
5. Copy goes through `t()`; new keys in `en` **and** `es` (catalogue test).

## 1. Register a route

Add one entry to `ROUTES` in `src/nav/routes.ts`. Keep `App.tsx` and the
registry in sync (N2 owns `App.tsx`). Param names are fixed: `wsId`,
`projectId`, `runId`, `trialId`, `specId`, `experimentId`, `dataSourceId`,
`modelId`, `deploymentId` (the registry matches the pathname itself, so
`App.tsx` may still say `/workspaces/:id`).

```ts
{
  id: 'project.runs',                 // `<level>.<page>`, unique
  path: `${P}/runs`,                  // W = '/workspaces/:wsId', P = `${W}/projects/:projectId`
  level: 'project',                   // workspace | project | auto | global | account | admin | public
  section: 'runs',                    // nav item to highlight (null = none)
  title: 'app.pageTitles.runs',       // document.title key (common.json)
  crumb: 'runs',                      // nav:crumbs.* key ...
},
{
  id: 'project.run',
  path: '/runs/:runId',
  level: 'auto',                      // project level once the run (and its project) is known
  section: 'runs',
  title: 'app.pageTitles.run',
  crumb: ({ params, t }) => t('run', { id: params.runId!.slice(0, 6) }),  // ... or a resolver
  parent: 'project.runs',             // breadcrumb parent; omit for section roots
},
```

- **Level roots are automatic**: workspace pages start with the workspace
  crumb, project pages with workspace + project, admin pages with "Platform
  admin". `parent` only describes the chain *below* that root.
- **`auto`** = workspace-scoped URL that renders at project level when a
  project is known: path param, then `?project=<id>`, then the loaded entity
  (run, model; a deployment via its run or model). Links to workspace-scoped
  `auto` routes keep `?project=` at project level.
- **Resolver labels** read `entities` (`workspace`, `project`, `run`,
  `trial`, `deployment`, `model`, `pipeline`, `dataset`, `experiment`) and
  must return a generic fallback while loading:
  `({ entities, t }) => entities.model?.name ?? t('model')`.
  Experiment names go through `displayExperimentName()` (hides
  `pipeline-studio:`).
- Need a new entity? Add it to `NavEntities` and fetch it in
  `useNavContext.ts` **with the same query key the page uses**.
- New crumb labels: `nav.json` `crumbs` (en + es). New titles:
  `common.json` `app.pageTitles` (en + es). `src/nav/resolve.test.ts` checks
  that every key exists, ids/paths are unique and every parent exists; add
  your path to its `matchRoute` / `buildBreadcrumbs` tables.
- `routeTitles.ts` is derived from the registry; never edit it.

## 2. Read where the user is

```ts
import { useNavContext } from '@/nav/useNavContext';
const nav = useNavContext();
nav.level;          // 'project' | 'workspace' | 'global' | 'account' | 'admin' | 'public'
nav.section;        // 'runs' ... -> sidebar active item (aria-current="page")
nav.wsId; nav.projectId;
nav.entities.project?.name;
nav.route?.id;      // 'project.run'
```

Shell helpers (N1): `navItemsFor(level)` (6 project / 4 workspace items with
lucide icons and `nav:sections.*` labels), `SETTINGS_NAV` (footer),
`sectionHref(item.routeId, nav, nav.level)` for the link.

## 3. Breadcrumbs (shell)

```tsx
import { Breadcrumbs, BreadcrumbHost } from '@/nav/Breadcrumbs';
import { useBreadcrumbs } from '@/nav/useBreadcrumbs';
import { parentCrumb } from '@/nav/resolve';

<BreadcrumbHost>           {/* wrap the whole shell: top bar + <Outlet/> */}
  <header><Breadcrumbs /></header>
  <Outlet />
</BreadcrumbHost>

const up = parentCrumb(useBreadcrumbs());   // mobile up-arrow: up?.to, t('core.upTo', { label: up.label })
```

`<Breadcrumbs />` renders `nav[aria-label=Breadcrumb] > ol > li`, ancestors as
links, the last crumb `aria-current="page"`; under `md` only the current page
shows. Until the shell wraps itself in `BreadcrumbHost`, a v2 `PageHeader`
renders the trail inline, so migrated pages never lose it.

## 4. Page header

```tsx
import { Rocket, Play, Trash2 } from 'lucide-react';
import { PageHeader } from '@/components/ui/PageHeader';

<PageHeader
  title={t('run.title', { id })}
  status={<StatusPill status={run.status} />}
  meta={<><Link to={pipelineHref}>{pipelineName}</Link><span>{t('run.models', { count })}</span></>}
  primary={{ label: t('run.deployBest'), icon: Rocket, onClick: openDeploy }}
  secondary={[{ label: t('run.trainAgain'), to: pipelineHref }]}
  overflow={[
    { label: t('run.register'), onSelect: register },
    { label: t('run.modelCard'), to: modelCardHref },
    { type: 'separator' },
    {
      label: t('run.cancel'),
      destructive: true,
      disabled: !cancellable,
      onSelect: () => cancel.mutate(),
      confirm: { title: t('run.cancelTitle'), body: t('run.cancelBody'), confirmLabel: t('run.cancel') },
    },
  ]}
  tabs={<Tabs {...tab.tabsProps} />}
/>
```

`HeaderAction` = `{ label, icon?, onClick? | to? | menu?, disabled?, title? }`.
`to` renders a link styled as a button; `menu` makes a menu button:

```tsx
primary={{
  label: t('pipelines.new'),
  icon: Plus,
  menu: [
    { label: t('pipelines.newPipeline'), onSelect: createPipeline },
    { label: t('pipelines.fromTemplate'), to: templatesHref },
    { type: 'separator' },
    { label: t('pipelines.quickTrain'), to: wizardHref },
  ],
}}
secondary={[{ label: t('trial.improve'), menu: [{ label: t('trial.tune'), onSelect: tune }, { label: t('trial.ensemble'), onSelect: ensemble }] }]}
```

Behaviour you get for free: primary is `accent-600`; a third secondary moves to
the overflow (with a dev warning); under 768px all secondaries fold into the
overflow (menus become labelled groups) and the primary stays; destructive
items sort last after a separator. Status sits outside the `<h1>`, so
`getByRole('heading', { name: title })` still matches.

## 5. Overflow menu on its own

```tsx
import { OverflowMenu, type MenuEntry } from '@/components/ui/OverflowMenu';
<OverflowMenu items={entries} />                               // "..." icon button, "More actions"
<OverflowMenu items={entries} label={t('x.tools')} icon={Wrench} align="start" />
```

`MenuEntry` = action `{ label, icon?, onSelect? | to?, disabled?, destructive?, hint?, confirm? }`
| `{ type: 'separator' }` | `{ type: 'heading', label }` (starts a `role=group`).
Keyboard: Enter / Space / ArrowDown open on the first item, ArrowUp on the
last; arrows, Home, End and typeahead move (disabled items skipped); Escape
closes and refocuses the trigger; Tab and outside clicks close. Tests:
`getByRole('button', { name: 'More actions' })`, then `getByRole('menuitem', { name })`.

## 6. URL tabs

```tsx
import { useUrlTab } from '@/nav/useUrlTab';
const tab = useUrlTab({
  tabs: [
    { value: 'leaderboard', label: t('run.tabs.leaderboard'), badge: count },
    { value: 'compare', label: t('run.tabs.compare') },
    { value: 'forecast', label: t('run.tabs.forecast'), disabled: !isTimeSeries },
  ],
  'aria-label': t('run.tabs.label'),
  // defaultValue: 'log'  (default: first enabled tab, kept out of the URL)
  // param: 'tab'
});

<PageHeader title={...} tabs={<Tabs {...tab.tabsProps} />} />
<div {...tab.panelProps}>{tab.value === 'compare' ? <ComparePanel /> : <Leaderboard />}</div>
<Link to={tab.hrefFor('compare')}>...</Link>   // "?tab=compare" (keeps other params)
```

Switching replaces the history entry. Unknown or disabled `?tab=` values fall
back to the default. Old sibling URLs (`/runs/:id/results`) become
`<Navigate replace to="/runs/:id?tab=leaderboard" />` (N2).

## 7. Last-project landing (N1 wires it)

```ts
import { useTrackLastProject, landingPath, workspaceLandingPath, forgetProject } from '@/nav/lastProject';
useTrackLastProject();                         // once, in the shell
navigate(landingPath(user.id));                // after sign-in: last project -> last workspace -> '/'
<Link to={workspaceLandingPath(user.id, ws.id)} />  // switcher / logo
forgetProject(user.id, projectId);             // landing hit 403/404
```

Per-user localStorage key `mlflow.nav-memory.v1:<userId>`, ids only, every
access in try/catch. It deliberately sits outside the `pycaret.` / `pycaret-`
prefixes that sign-out wipes (`state/session.ts`), so "sign out, sign in"
still lands on the last project.

## 8. Migrating a page (N12 checklist)

1. The route is in the registry with the right `section`, `parent` and crumb.
2. Delete `BackButton` and the hand-rolled trail; drop `breadcrumb`.
3. `subtitle` -> `meta`; `actions` -> `primary` / `secondary` / `overflow`
   (one primary; destructive ones to overflow with `confirm`).
4. Sibling pages / local tab state that should be linkable -> `useUrlTab`.
5. Tests: wrap in `QueryClientProvider` + `MemoryRouter` at the real path;
   page tests that mock `@/api/endpoints` must also return the workspace /
   project (and entity) the trail loads, and allow those names in
   `expectNoRawLiterals`. Query links inside dialogs with `within(dialog)`
   (the trail adds links to the page). See `pages/workspaces.i18n.test.tsx`
   (notebooks cases).
