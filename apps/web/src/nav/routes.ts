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
  Package,
  Play,
  Rocket,
  Settings,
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
  | 'projects'
  | 'overview'
  | 'data'
  | 'pipelines'
  | 'runs'
  | 'models'
  | 'deployments'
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
  // ── public (signed out)
  { id: 'public.login', path: '/login', level: 'public', section: null, title: 'app.pageTitles.signIn', crumb: 'account' },
  { id: 'public.signup', path: '/signup', level: 'public', section: null, title: 'app.pageTitles.signUp', crumb: 'account' },
  { id: 'public.setup', path: '/setup', level: 'public', section: null, title: 'app.pageTitles.setup', crumb: 'account' },
  { id: 'public.forgotPassword', path: '/forgot-password', level: 'public', section: null, title: 'app.pageTitles.forgotPassword', crumb: 'account' },
  { id: 'public.resetPassword', path: '/reset-password', level: 'public', section: null, title: 'app.pageTitles.resetPassword', crumb: 'account' },
  { id: 'public.verifyEmail', path: '/verify-email', level: 'public', section: null, title: 'app.pageTitles.verifyEmail', crumb: 'account' },
  { id: 'public.terms', path: '/legal/terms', level: 'public', section: null, title: 'app.pageTitles.terms', crumb: 'account' },
  { id: 'public.privacy', path: '/legal/privacy', level: 'public', section: null, title: 'app.pageTitles.privacy', crumb: 'account' },
  { id: 'public.cookies', path: '/legal/cookies', level: 'public', section: null, title: 'app.pageTitles.cookies', crumb: 'account' },

  // ── global
  { id: 'global.workspaces', path: '/', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },
  { id: 'global.workspacesList', path: '/workspaces', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },

  // ── workspace level
  { id: 'workspace.projects', path: W, level: 'workspace', section: 'projects', title: 'app.pageTitles.workspace', crumb: 'projects' },
  { id: 'workspace.home', path: `${W}/home`, level: 'workspace', section: 'projects', title: 'app.pageTitles.dashboard', crumb: 'projects' },
  { id: 'workspace.useCases', path: `${W}/use-cases`, level: 'workspace', section: 'projects', title: 'app.pageTitles.useCases', crumb: 'useCases' },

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
  { id: 'workspace.datasetProfile', path: `${W}/datasets/:dataSourceId/profile`, level: 'auto', section: 'data', title: 'app.pageTitles.dataProfile', crumb: 'profile', parent: 'workspace.dataset' },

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
  { id: 'workspace.approvals', path: `${W}/approvals`, level: 'auto', section: 'models', title: 'app.pageTitles.approvals', crumb: 'approvals', parent: 'workspace.models' },
  { id: 'workspace.lineage', path: `${W}/lineage`, level: 'auto', section: 'models', title: 'app.pageTitles.lineage', crumb: 'lineage', parent: 'workspace.models' },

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
  { id: 'workspace.monitoring', path: `${W}/monitoring`, level: 'auto', section: 'deployments', title: 'app.pageTitles.monitoring', crumb: 'health', parent: 'workspace.deployments' },
  { id: 'workspace.drift', path: `${W}/drift`, level: 'auto', section: 'deployments', title: 'app.pageTitles.drift', crumb: 'drift', parent: 'workspace.deployments' },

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
  { id: 'workspace.admin', path: `${W}/admin`, level: 'workspace', section: 'settings', title: 'app.pageTitles.workspaceSettings', crumb: 'general', parent: 'workspace.settings' },
  { id: 'workspace.integrations', path: `${W}/admin/integrations`, level: 'workspace', section: 'settings', title: 'app.pageTitles.integrations', crumb: 'integrations', parent: 'workspace.settings' },
  { id: 'workspace.members', path: `${W}/members`, level: 'workspace', section: 'settings', title: 'app.pageTitles.members', crumb: 'members', parent: 'workspace.settings' },
  { id: 'workspace.billing', path: `${W}/billing`, level: 'workspace', section: 'settings', title: 'app.pageTitles.usagePlan', crumb: 'usagePlan', parent: 'workspace.settings' },
  { id: 'workspace.connections', path: `${W}/connections`, level: 'workspace', section: 'settings', title: 'app.pageTitles.connections', crumb: 'connections', parent: 'workspace.settings' },
  { id: 'workspace.secrets', path: `${W}/secrets`, level: 'workspace', section: 'settings', title: 'app.pageTitles.secrets', crumb: 'secrets', parent: 'workspace.settings' },
  { id: 'workspace.llm', path: `${W}/llm`, level: 'workspace', section: 'settings', title: 'app.pageTitles.llm', crumb: 'llm', parent: 'workspace.settings' },
  { id: 'workspace.webhooks', path: `${W}/webhooks`, level: 'workspace', section: 'settings', title: 'app.pageTitles.webhooks', crumb: 'webhooks', parent: 'workspace.settings' },
  { id: 'workspace.git', path: `${W}/git`, level: 'workspace', section: 'settings', title: 'app.pageTitles.git', crumb: 'git', parent: 'workspace.settings' },
  { id: 'workspace.schedules', path: `${W}/schedules`, level: 'workspace', section: 'settings', title: 'app.pageTitles.schedules', crumb: 'automation', parent: 'workspace.settings' },
  { id: 'workspace.templates', path: `${W}/templates`, level: 'workspace', section: 'settings', title: 'app.pageTitles.templates', crumb: 'templates', parent: 'workspace.settings' },

  // ── project level
  { id: 'project.overview', path: P, level: 'project', section: 'overview', title: 'app.pageTitles.project', crumb: 'overview' },
  { id: 'project.notebooks', path: `${P}/notebooks`, level: 'project', section: 'overview', title: 'app.pageTitles.notebooks', crumb: 'notebooks' },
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
  // Runs have flat URLs; the project comes from the loaded run.
  { id: 'project.run', path: '/runs/:runId', level: 'auto', section: 'runs', title: 'app.pageTitles.run', crumb: runLabel, parent: 'project.runs' },
  { id: 'project.runResults', path: '/runs/:runId/results', level: 'auto', section: 'runs', title: 'app.pageTitles.runResults', crumb: 'results', parent: 'project.run' },
  { id: 'project.runCompare', path: '/runs/:runId/compare', level: 'auto', section: 'runs', title: 'app.pageTitles.compareTrials', crumb: 'compare', parent: 'project.run' },
  { id: 'project.runForecast', path: '/runs/:runId/forecast', level: 'auto', section: 'runs', title: 'app.pageTitles.forecast', crumb: 'forecast', parent: 'project.run' },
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

  // ── account (user menu)
  { id: 'account.profile', path: '/account', level: 'account', section: 'account', title: 'app.pageTitles.account', crumb: 'account' },
  { id: 'account.apiKeys', path: '/account/api-keys', level: 'account', section: 'account', title: 'app.pageTitles.apiKeys', crumb: 'apiKeys', parent: 'account.profile' },

  // ── platform admin (superusers, user menu)
  { id: 'admin.hub', path: '/admin', level: 'admin', section: 'admin', title: 'app.pageTitles.platformUsers', crumb: 'platformUsers' },
  { id: 'admin.users', path: '/admin/users', level: 'admin', section: 'admin', title: 'app.pageTitles.platformUsers', crumb: 'platformUsers' },
  { id: 'admin.audit', path: '/admin/audit', level: 'admin', section: 'admin', title: 'app.pageTitles.auditLog', crumb: 'auditLog' },
  { id: 'admin.queues', path: '/admin/queues', level: 'admin', section: 'admin', title: 'app.pageTitles.queues', crumb: 'queues' },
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
}

/** Project nav, in workflow order (spec 2.2). */
export const PROJECT_NAV: readonly NavItemDef[] = [
  { section: 'overview', label: 'overview', icon: LayoutDashboard, routeId: 'project.overview' },
  { section: 'data', label: 'data', icon: Database, routeId: 'workspace.data' },
  { section: 'pipelines', label: 'pipelines', icon: Workflow, routeId: 'project.pipelines' },
  { section: 'runs', label: 'runs', icon: Play, routeId: 'project.runs' },
  { section: 'models', label: 'models', icon: Package, routeId: 'workspace.models' },
  { section: 'deployments', label: 'deployments', icon: Rocket, routeId: 'workspace.deployments' },
];

/** Workspace nav (spec 2.2). Settings lives in the sidebar footer: `SETTINGS_NAV`. */
export const WORKSPACE_NAV: readonly NavItemDef[] = [
  { section: 'projects', label: 'projects', icon: FolderKanban, routeId: 'workspace.projects' },
  { section: 'data', label: 'data', icon: Database, routeId: 'workspace.data' },
  { section: 'models', label: 'models', icon: Package, routeId: 'workspace.models' },
  { section: 'deployments', label: 'deployments', icon: Rocket, routeId: 'workspace.deployments' },
];

/** Sidebar footer item (both levels). */
export const SETTINGS_NAV: NavItemDef = {
  section: 'settings',
  label: 'settings',
  icon: Settings,
  routeId: 'workspace.settings',
};

/** Nav items of a level (empty for levels without a sidebar nav). */
export function navItemsFor(level: NavLevel): readonly NavItemDef[] {
  if (level === 'project') return PROJECT_NAV;
  if (level === 'workspace') return WORKSPACE_NAV;
  return [];
}
