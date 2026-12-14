/**
 * Route registry: the single source of truth for every page of the app.
 *
 * Each entry declares its URL pattern, the nav level it lives at, the nav
 * section it highlights, its `document.title` key, its breadcrumb label and
 * its breadcrumb parent. `useNavContext`, `useBreadcrumbs`, the page title
 * (`routeTitles.ts`), the sidebar active item and the command palette all
 * read from here, so a page never builds its own trail.
 *
 * Patterns use the same param names everywhere (`wsId`, `projectId`,
 * `runId`, ...) even where `App.tsx` historically used another name
 * (`/workspaces/:id`): the registry matches the pathname itself.
 *
 * Adding a page: add one entry below (see
 * `docs/superpowers/specs/2026-11-21-navigation-n0-api.md`).
 */
import type { LucideIcon } from 'lucide-react';
import {
  Database,
  FolderKanban,
  LayoutDashboard,
  Lightbulb,
  Layers,
  FileBarChart,
  Package,
  Play,
  Rocket,
  Settings,
  TerminalSquare,
  Workflow,
} from 'lucide-react';
import type { en } from '@/i18n/resources';
import { SETTINGS_SECTION_LABELS, isSettingsSection } from '@/nav/settingsSections';
import type {
  DataSource,
  Deployment,
  Experiment,
  PipelineSpecRead,
  Project,
  RegisteredModel,
  Run,
  Trial,
  Workspace,
} from '@/api/types';

/** `document.title` key (common namespace). */
export type TitleKey = `app.pageTitles.${keyof typeof en.common.app.pageTitles & string}`;
/** Breadcrumb label key (`nav:crumbs.*`). */
export type CrumbKey = keyof typeof en.nav.crumbs & string;

/**
 * Where a route sits.
 * - `workspace` / `project`: the two nav levels of the shell.
 * - `auto`: workspace-scoped URL that renders at project level when a
 *   project is known (path param, `?project=`, or the loaded entity, e.g. a
 *   deployment's run), else at workspace level.
 * - `global` (workspace list), `account`, `admin` (platform admin),
 *   `public` (signed-out pages).
 */
export type RouteLevel = 'workspace' | 'project' | 'auto' | 'global' | 'account' | 'admin' | 'public';
/** The level a page actually renders at (`auto` resolved). */
export type NavLevel = Exclude<RouteLevel, 'auto'>;

/** Nav item a route highlights. Workspace level: projects, data, models, deployments, settings. */
export type NavSection =
  | 'start'
  | 'projects'
  | 'overview'
  | 'data'
  | 'pipelines'
  | 'runs'
  | 'models'
  | 'deployments'
  | 'reports'
  | 'settings'
  | 'account'
  | 'admin';

/** Entities `useNavContext` loads for the current URL. */
export interface NavEntities {
  workspace?: Workspace;
  project?: Project;
  experiment?: Experiment;
  pipeline?: PipelineSpecRead;
  run?: Run;
  trial?: Trial;
  dataset?: DataSource;
  model?: RegisteredModel;
  deployment?: Deployment;
}

/** What a breadcrumb label resolver receives. */
export interface CrumbArgs {
  params: Readonly<Record<string, string | undefined>>;
  entities: NavEntities;
  /** `nav:crumbs.*` translator. */
  t: (key: CrumbKey, vars?: Record<string, string>) => string;
}

/**
 * Breadcrumb label: a static `nav:crumbs.*` key, or a resolver for labels
 * that come from data (entity name). A resolver returns the label; while the
 * entity is loading it should return a generic fallback (`t('run')`).
 */
export type CrumbSpec = CrumbKey | ((args: CrumbArgs) => string);

export interface RouteDef {
  /** Stable id, `<level>.<page>`. Used as `parent` and in tests. */
  id: string;
  /** react-router path pattern. */
  path: string;
  level: RouteLevel;
  /** Nav item to highlight; `null` = none (e.g. the workspace list). */
  section: NavSection | null;
  /** `document.title` page name. */
  title: TitleKey;
  /** Breadcrumb label of this page. */
  crumb: CrumbSpec;
  /**
   * Breadcrumb parent (route id). Leave out for section roots: the level's
   * root crumbs (workspace, project) are prepended automatically.
   */
  parent?: string;
}

const W = '/workspaces/:wsId';
const P = `${W}/projects/:projectId`;

/** Hide the internal prefix of pipeline-backed experiments (`pipeline-studio:Pipeline A`). */
export function displayExperimentName(name: string): string {
  return name.replace(/^pipeline-studio:/, '');
}

const runLabel = ({ params, t }: CrumbArgs) => t('run', { id: (params.runId ?? '').slice(0, 6) });

// Order does not matter: matching is ranked (static segments beat params).
export const ROUTES: readonly RouteDef[] = [
  // â”€â”€ public (signed out)
  { id: 'public.login', path: '/login', level: 'public', section: null, title: 'app.pageTitles.signIn', crumb: 'account' },
  { id: 'public.signup', path: '/signup', level: 'public', section: null, title: 'app.pageTitles.signUp', crumb: 'account' },
  { id: 'public.setup', path: '/setup', level: 'public', section: null, title: 'app.pageTitles.setup', crumb: 'account' },
  { id: 'public.forgotPassword', path: '/forgot-password', level: 'public', section: null, title: 'app.pageTitles.forgotPassword', crumb: 'account' },
  { id: 'public.resetPassword', path: '/reset-password', level: 'public', section: null, title: 'app.pageTitles.resetPassword', crumb: 'account' },
  { id: 'public.verifyEmail', path: '/verify-email', level: 'public', section: null, title: 'app.pageTitles.verifyEmail', crumb: 'account' },
  { id: 'public.terms', path: '/legal/terms', level: 'public', section: null, title: 'app.pageTitles.terms', crumb: 'account' },
  { id: 'public.privacy', path: '/legal/privacy', level: 'public', section: null, title: 'app.pageTitles.privacy', crumb: 'account' },
  { id: 'public.cookies', path: '/legal/cookies', level: 'public', section: null, title: 'app.pageTitles.cookies', crumb: 'account' },
  { id: 'public.status', path: '/status', level: 'public', section: null, title: 'app.pageTitles.status', crumb: 'account' },

  // â”€â”€ global
  { id: 'global.workspaces', path: '/', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },
  // Deep links from docs/learning (`nav/go.ts`): redirects, never rendered.
  { id: 'global.go', path: '/go/:section', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },
  { id: 'global.workspaceTransfer', path: '/workspace-transfers/:id', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },
  { id: 'global.workspacesList', path: '/workspaces', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },

  // â”€â”€ workspace level
  { id: 'workspace.projects', path: W, level: 'workspace', section: 'projects', title: 'app.pageTitles.workspace', crumb: 'projects' },
  { id: 'workspace.useCases', path: `${W}/use-cases`, level: 'workspace', section: 'projects', title: 'app.pageTitles.useCases', crumb: 'useCases' },
  { id: 'workspace.start', path: `${W}/start`, level: 'workspace', section: 'start', title: 'app.pageTitles.start', crumb: 'start' },

  // Workspace-wide lists across every project (the sidebar lands here when no project can be picked for the user).
  { id: 'workspace.pipelines', path: `${W}/pipelines`, level: 'workspace', section: 'pipelines', title: 'app.pageTitles.pipelines', crumb: 'pipelines' },
  { id: 'workspace.reports', path: `${W}/reports`, level: 'workspace', section: 'reports', title: 'app.pageTitles.reports', crumb: 'reports' },
  { id: 'workspace.dashboards', path: `${W}/dashboards`, level: 'workspace', section: 'reports', title: 'app.pageTitles.dashboards', crumb: 'dashboards' },
  {
    id: 'workspace.dashboard',
    path: `${W}/dashboards/:dashboardId`,
    level: 'workspace',
    section: 'reports',
    title: 'app.pageTitles.dashboard',
    crumb: 'dashboard',
    parent: 'workspace.dashboards',
  },
  { id: 'workspace.runBoards', path: `${W}/runboards`, level: 'workspace', section: 'runs', title: 'app.pageTitles.runBoards', crumb: 'runBoards' },
  { id: 'workspace.runBoard', path: `${W}/runboards/:dashId`, level: 'workspace', section: 'runs', title: 'app.pageTitles.runBoard', crumb: 'runBoard', parent: 'workspace.runBoards' },
  { id: 'workspace.report', path: `${W}/reports/:reportId`, level: 'workspace', section: 'reports', title: 'app.pageTitles.report', crumb: 'report', parent: 'workspace.reports' },
  { id: 'workspace.orchestration', path: `${W}/orchestration`, level: 'workspace', section: 'pipelines', title: 'app.pageTitles.orchestration', crumb: 'orchestration', parent: 'workspace.pipelines' },
  { id: 'workspace.orchestrationDetail', path: `${W}/orchestration/:pipelineId`, level: 'workspace', section: 'pipelines', title: 'app.pageTitles.orchestrationDetail', crumb: 'orchestrationDetail', parent: 'workspace.orchestration' },
  { id: 'workspace.runs', path: `${W}/runs`, level: 'workspace', section: 'runs', title: 'app.pageTitles.runs', crumb: 'runs' },

  { id: 'workspace.data', path: `${W}/datasets`, level: 'auto', section: 'data', title: 'app.pageTitles.datasets', crumb: 'data' },
  {
    id: 'workspace.dataset',
    path: `${W}/datasets/:dataSourceId`,
    level: 'auto',
    section: 'data',
    title: 'app.pageTitles.dataset',
    crumb: ({ entities, t }) => entities.dataset?.name ?? t('dataset'),
    parent: 'workspace.data',
  },
  { id: 'workspace.prepare', path: `${W}/prepare`, level: 'auto', section: 'data', title: 'app.pageTitles.prepareData', crumb: 'prepareData', parent: 'workspace.data' },
  { id: 'workspace.prepareEdit', path: `${W}/prepare/:dataSourceId`, level: 'auto', section: 'data', title: 'app.pageTitles.prepareData', crumb: 'prepareData', parent: 'workspace.dataset' },
  { id: 'workspace.customers', path: `${W}/customers`, level: 'auto', section: 'data', title: 'app.pageTitles.customers', crumb: 'customers', parent: 'workspace.data' },
  { id: 'workspace.labeling', path: `${W}/labeling`, level: 'auto', section: 'data', title: 'app.pageTitles.labeling', crumb: 'labeling', parent: 'workspace.data' },
  { id: 'workspace.labelingProject', path: `${W}/labeling/:projectId`, level: 'auto', section: 'data', title: 'app.pageTitles.labelingProject', crumb: 'labelingProject', parent: 'workspace.labeling' },
  { id: 'workspace.featureStore', path: `${W}/feature-store`, level: 'auto', section: 'data', title: 'app.pageTitles.featureStore', crumb: 'featureStore', parent: 'workspace.data' },
  { id: 'workspace.queries', path: `${W}/queries`, level: 'auto', section: 'data', title: 'app.pageTitles.queries', crumb: 'queries', parent: 'workspace.data' },
  { id: 'workspace.datasetProfile', path: `${W}/datasets/:dataSourceId/profile`, level: 'auto', section: 'data', title: 'app.pageTitles.dataProfile', crumb: 'profile', parent: 'workspace.dataset' },

  { id: 'workspace.imageSource', path: `${W}/image-sources/:sourceId`, level: 'auto', section: 'data', title: 'app.pageTitles.imageSource', crumb: 'imageSource', parent: 'workspace.data' },

  { id: 'workspace.models', path: `${W}/models`, level: 'auto', section: 'models', title: 'app.pageTitles.models', crumb: 'models' },
  {
    id: 'workspace.model',
    path: `${W}/models/:modelId`,
    level: 'auto',
    section: 'models',
    title: 'app.pageTitles.model',
    crumb: ({ entities, t }) => entities.model?.name ?? t('model'),
    parent: 'workspace.models',
  },

  { id: 'workspace.ragOps', path: `${W}/rag`, level: 'auto', section: 'models', title: 'app.pageTitles.ragOps', crumb: 'ragOps', parent: 'workspace.models' },

  // Models trained from code (training jobs) or imported: served on the workspace's machines.
  { id: 'workspace.modelPackages', path: `${W}/model-packages`, level: 'auto', section: 'models', title: 'app.pageTitles.modelPackages', crumb: 'modelPackages' },
  { id: 'workspace.modelPackage', path: `${W}/model-packages/:packageId`, level: 'auto', section: 'models', title: 'app.pageTitles.modelPackage', crumb: 'modelPackage', parent: 'workspace.modelPackages' },

  { id: 'workspace.deployments', path: `${W}/deployments`, level: 'auto', section: 'deployments', title: 'app.pageTitles.deployments', crumb: 'deployments' },
  {
    id: 'workspace.deployment',
    path: '/deployments/:deploymentId',
    level: 'auto',
    section: 'deployments',
    title: 'app.pageTitles.deployment',
    crumb: ({ entities, t }) => entities.deployment?.endpoint_slug ?? t('deployment'),
    parent: 'workspace.deployments',
  },

  // Settings hub: /settings/:settingsTab = general, members, usage, connections, integrations, automation, templates.
  { id: 'workspace.settings', path: `${W}/settings`, level: 'workspace', section: 'settings', title: 'app.pageTitles.settings', crumb: 'settings' },
  {
    id: 'workspace.settingsSection',
    path: `${W}/settings/:settingsTab`,
    level: 'workspace',
    section: 'settings',
    title: 'app.pageTitles.settings',
    crumb: ({ params, t }) =>
      isSettingsSection(params.settingsTab) ? t(SETTINGS_SECTION_LABELS[params.settingsTab] as CrumbKey) : t('settings'),
    parent: 'workspace.settings',
  },

  { id: 'workspace.auditLogs', path: `${W}/audit-logs`, level: 'workspace', section: 'settings', title: 'app.pageTitles.auditLog', crumb: 'auditLog', parent: 'workspace.settings' },

  // â”€â”€ project level
  { id: 'project.overview', path: P, level: 'project', section: 'overview', title: 'app.pageTitles.project', crumb: 'overview' },
  { id: 'project.notebooks', path: `${P}/notebooks`, level: 'project', section: 'overview', title: 'app.pageTitles.notebooks', crumb: 'notebooks' },
  { id: 'project.notebook', path: `${P}/notebooks/:notebookId`, level: 'project', section: 'overview', title: 'app.pageTitles.notebooks', crumb: 'notebook', parent: 'project.notebooks' },
  { id: 'workspace.notebookServers', path: `${W}/notebook-servers`, level: 'workspace', section: 'projects', title: 'app.pageTitles.notebookServers', crumb: 'notebookServers' },
  { id: 'project.analyses', path: `${P}/analyses`, level: 'project', section: 'overview', title: 'app.pageTitles.analyses', crumb: 'analyses' },
  { id: 'project.pipelines', path: `${P}/pipeline-studio`, level: 'project', section: 'pipelines', title: 'app.pageTitles.pipelines', crumb: 'pipelines' },
  {
    id: 'project.pipeline',
    path: `${P}/pipeline-studio/:specId`,
    level: 'project',
    section: 'pipelines',
    title: 'app.pageTitles.pipelineEditor',
    crumb: ({ entities, t }) => entities.pipeline?.name ?? t('pipeline'),
    parent: 'project.pipelines',
  },
  { id: 'project.quickTrain', path: `${P}/experiments/new`, level: 'project', section: 'pipelines', title: 'app.pageTitles.newExperiment', crumb: 'quickTrain', parent: 'project.pipelines' },
  { id: 'project.runs', path: `${P}/runs`, level: 'project', section: 'runs', title: 'app.pageTitles.runs', crumb: 'runs' },
  {
    id: 'project.experiment',
    path: `${P}/experiments/:experimentId`,
    level: 'project',
    section: 'runs',
    title: 'app.pageTitles.experiment',
    crumb: ({ entities, t }) =>
      entities.experiment ? displayExperimentName(entities.experiment.name) : t('experiment'),
    parent: 'project.runs',
  },
  { id: 'project.tracking', path: `${P}/tracking`, level: 'project', section: 'runs', title: 'app.pageTitles.tracking', crumb: 'tracking', parent: 'project.runs' },
  { id: 'project.optimization', path: `${P}/optimization`, level: 'project', section: 'runs', title: 'app.pageTitles.optimization', crumb: 'optimization', parent: 'project.runs' },
  { id: 'project.optimizationStudy', path: `${P}/optimization/:studyId`, level: 'project', section: 'runs', title: 'app.pageTitles.optimizationStudy', crumb: 'optimizationStudy', parent: 'project.optimization' },
  { id: 'project.trackingCompare', path: `${P}/tracking/compare`, level: 'project', section: 'runs', title: 'app.pageTitles.trackingCompare', crumb: 'trackingCompare', parent: 'project.runs' },
  // Training jobs: your own code on the workspace's machines.
  { id: 'project.trainingJobs', path: `${P}/training-jobs`, level: 'project', section: 'runs', title: 'app.pageTitles.trainingJobs', crumb: 'trainingJobs', parent: 'project.runs' },
  { id: 'project.trainingJobNew', path: `${P}/training-jobs/new`, level: 'project', section: 'runs', title: 'app.pageTitles.newTrainingJob', crumb: 'newTrainingJob', parent: 'project.trainingJobs' },
  { id: 'project.trainingJob', path: `${P}/training-jobs/:jobId`, level: 'project', section: 'runs', title: 'app.pageTitles.trainingJob', crumb: 'trainingJob', parent: 'project.trainingJobs' },
  // Runs have flat URLs; the project comes from the loaded run.
  { id: 'project.run', path: '/runs/:runId', level: 'auto', section: 'runs', title: 'app.pageTitles.run', crumb: runLabel, parent: 'project.runs' },
  { id: 'project.runModelCard', path: '/runs/:runId/model-card', level: 'auto', section: 'runs', title: 'app.pageTitles.modelCard', crumb: 'modelCard', parent: 'project.run' },
  {
    id: 'project.trial',
    path: '/runs/:runId/trials/:trialId',
    level: 'auto',
    section: 'runs',
    title: 'app.pageTitles.trial',
    crumb: ({ entities, t }) => entities.trial?.name || entities.trial?.model_id || t('modelCandidate'),
    parent: 'project.run',
  },

  // â”€â”€ account (user menu)
  { id: 'account.profile', path: '/account', level: 'account', section: 'account', title: 'app.pageTitles.account', crumb: 'account' },
  { id: 'account.evidenceVerify', path: '/evidence/verify', level: 'account', section: 'account', title: 'app.pageTitles.evidenceVerify', crumb: 'evidenceVerify' },

  { id: 'account.device', path: '/device', level: 'account', section: 'account', title: 'app.pageTitles.deviceSignIn', crumb: 'deviceSignIn' },

  // â”€â”€ platform admin (superusers, user menu)
  { id: 'admin.hub', path: '/admin', level: 'admin', section: 'admin', title: 'app.pageTitles.platformUsers', crumb: 'platformUsers' },
  { id: 'admin.users', path: '/admin/users', level: 'admin', section: 'admin', title: 'app.pageTitles.platformUsers', crumb: 'platformUsers' },
];

const BY_ID = new Map(ROUTES.map((r) => [r.id, r]));

/** Registry entry by id; throws on an unknown id (a typo is a bug). */
export function routeById(id: string): RouteDef {
  const r = BY_ID.get(id);
  if (!r) throw new Error(`Unknown route id: ${id}`);
  return r;
}

/** One item of the sidebar / mobile tab bar. */
export interface NavItemDef {
  section: NavSection;
  /** `nav:sections.*` label key. */
  label: keyof typeof en.nav.sections & string;
  icon: LucideIcon;
  /** Route the item links to. */
  routeId: string;
  /**
   * `project`: the page lives inside a project; without one the item goes to
   * the last-used project, the only project, or `workspaceRouteId` (never a popover).
   * `either`: a workspace-level page exists and takes the project as a filter.
   * `workspace`: workspace-wide (the project list).
   */
  scope: 'workspace' | 'project' | 'either';
  /** `project` scope: workspace-wide page used when no project can be resolved. */
  workspaceRouteId?: string;
  /** Workspace pages listed under the item (indented in the sidebar, in "More" on mobile). */
  children?: readonly NavSubItemDef[];
}

/** A workspace page listed under a sidebar item. */
export interface NavSubItemDef {
  key: string;
  /** `nav:subItems.*` label key. */
  label: keyof typeof en.nav.subItems & string;
  icon: LucideIcon;
  routeId: string;
}

/**
 * The sidebar: one fixed list, the same on every screen (revision
 * 2026-11-22). Never filtered by level, so the user always sees the same
 * items in the same order; only the target changes with the context.
 */
export const MAIN_NAV: readonly NavItemDef[] = [
  // First on purpose: most buyers start from a business question, not from a project (GTM-4).
  { section: 'start', label: 'start', icon: Lightbulb, routeId: 'workspace.start', scope: 'workspace' },
  { section: 'projects', label: 'projects', icon: FolderKanban, routeId: 'workspace.projects', scope: 'workspace' },
  { section: 'overview', label: 'overview', icon: LayoutDashboard, routeId: 'project.overview', scope: 'project', workspaceRouteId: 'workspace.projects' },
  {
    section: 'data',
    label: 'data',
    icon: Database,
    routeId: 'workspace.data',
    scope: 'either',
    children: [
      { key: 'featureStore', label: 'featureStore', icon: Layers, routeId: 'workspace.featureStore' },
      { key: 'queries', label: 'queries', icon: TerminalSquare, routeId: 'workspace.queries' },
    ],
  },
  { section: 'pipelines', label: 'pipelines', icon: Workflow, routeId: 'project.pipelines', scope: 'project', workspaceRouteId: 'workspace.pipelines' },
  { section: 'runs', label: 'runs', icon: Play, routeId: 'project.runs', scope: 'project', workspaceRouteId: 'workspace.runs' },
  { section: 'models', label: 'models', icon: Package, routeId: 'workspace.models', scope: 'either' },
  { section: 'deployments', label: 'deployments', icon: Rocket, routeId: 'workspace.deployments', scope: 'either' },
  {
    section: 'reports',
    label: 'reports',
    icon: FileBarChart,
    routeId: 'workspace.reports',
    scope: 'workspace',
    children: [{ key: 'dashboards', label: 'dashboards', icon: LayoutDashboard, routeId: 'workspace.dashboards' }],
  },
];

/** Mobile bottom tab bar: fixed set (the rest goes under More). */
export const MOBILE_TAB_SECTIONS: readonly NavSection[] = ['data', 'pipelines', 'runs', 'deployments'];

/** Sidebar footer item. */
export const SETTINGS_NAV: NavItemDef = {
  section: 'settings',
  label: 'settings',
  icon: Settings,
  routeId: 'workspace.settings',
  scope: 'workspace',
};

/** Nav items (the same for every level; empty only where there is no app shell nav). */
export function navItemsFor(level: NavLevel): readonly NavItemDef[] {
  if (level === 'project' || level === 'workspace') return MAIN_NAV;
  return [];
}
