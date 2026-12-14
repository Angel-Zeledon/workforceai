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
  Beaker,
  BookMarked,
  BookOpen,
  Bot,
  Boxes,
  Brain,
  CalendarClock,
  ChartPie,
  Coins,
  Compass,
  Database,
  FileBarChart,
  FileCode2,
  FlaskConical,
  FolderKanban,
  GitBranch,
  Hammer,
  Home,
  Inbox,
  Layers,
  LayoutDashboard,
  LayoutTemplate,
  Library,
  Lightbulb,
  ListChecks,
  Network,
  NotebookPen,
  Package,
  Play,
  Puzzle,
  Rocket,
  ScrollText,
  Send,
  Settings,
  Shapes,
  Sigma,
  SlidersHorizontal,
  Sparkles,
  Tag,
  TerminalSquare,
  Users,
  Wand2,
  Workflow,
  Zap,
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

/**
 * Nav item a route highlights: one per sidebar item (`NAV_ITEMS`), plus
 * `settings`, `account` and `admin` for the pages outside the main nav.
 */
export type NavSection =
  // Home
  | 'home'
  | 'inbox'
  | 'requests'
  // Data
  | 'data'
  | 'prepare'
  | 'catalog'
  | 'transforms'
  | 'featureStore'
  | 'labeling'
  // Analyze
  | 'start'
  | 'queries'
  | 'explore'
  | 'science'
  | 'dashboards'
  | 'metrics'
  | 'semantic'
  | 'reports'
  | 'subscriptions'
  | 'customers'
  // Build
  | 'projects'
  | 'overview'
  | 'notebooks'
  | 'pipelines'
  | 'runs'
  | 'optimization'
  | 'trainingJobs'
  | 'analyses'
  | 'templates'
  | 'modelExtensions'
  // AI
  | 'llmEndpoints'
  | 'prompts'
  | 'traces'
  | 'rag'
  | 'knowledge'
  | 'agents'
  | 'finetune'
  // Ship
  | 'models'
  | 'modelPackages'
  | 'deployments'
  | 'costs'
  // Automate
  | 'workflows'
  | 'schedules'
  // Outside the main nav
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
  { id: 'public.status', path: '/status', level: 'public', section: null, title: 'app.pageTitles.status', crumb: 'account' },

  { id: 'public.agentChat', path: '/a/:token', level: 'public', section: null, title: 'app.pageTitles.agentChat', crumb: 'account' },
  // ── global
  { id: 'global.workspaces', path: '/', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },
  // Deep links from docs/learning (`nav/go.ts`): redirects, never rendered.
  { id: 'global.go', path: '/go/:section', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },
  { id: 'global.workspaceTransfer', path: '/workspace-transfers/:id', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },
  { id: 'global.workspacesList', path: '/workspaces', level: 'global', section: null, title: 'app.pageTitles.workspaces', crumb: 'workspaces' },

  // ── workspace level
  // Home (role home per persona) and the hand-off places.
  { id: 'workspace.home', path: W, level: 'workspace', section: 'home', title: 'app.pageTitles.home', crumb: 'home' },
  { id: 'workspace.inbox', path: `${W}/inbox`, level: 'workspace', section: 'inbox', title: 'app.pageTitles.inbox', crumb: 'inbox' },
  { id: 'workspace.requests', path: `${W}/requests`, level: 'workspace', section: 'requests', title: 'app.pageTitles.requests', crumb: 'requests' },

  { id: 'workspace.projects', path: `${W}/projects`, level: 'workspace', section: 'projects', title: 'app.pageTitles.projects', crumb: 'projects' },
  { id: 'workspace.useCases', path: `${W}/use-cases`, level: 'workspace', section: 'projects', title: 'app.pageTitles.useCases', crumb: 'useCases', parent: 'workspace.projects' },
  { id: 'workspace.start', path: `${W}/start`, level: 'workspace', section: 'start', title: 'app.pageTitles.start', crumb: 'start' },

  // Analyze (SQL, Explore, Dashboards, Semantic models and Subscriptions are placeholders
  // until their branches merge: they only swap the element in App.tsx).
  { id: 'workspace.queries', path: `${W}/queries`, level: 'workspace', section: 'queries', title: 'app.pageTitles.queries', crumb: 'queries' },
  { id: 'workspace.explore', path: `${W}/explore`, level: 'workspace', section: 'explore', title: 'app.pageTitles.explore', crumb: 'explore' },
  { id: 'workspace.science', path: `${W}/science`, level: 'workspace', section: 'science', title: 'app.pageTitles.science', crumb: 'science' },
  { id: 'workspace.dashboards', path: `${W}/dashboards`, level: 'workspace', section: 'dashboards', title: 'app.pageTitles.dashboards', crumb: 'dashboards' },
  { id: 'workspace.dashboard', path: `${W}/dashboards/:dashboardId`, level: 'workspace', section: 'dashboards', title: 'app.pageTitles.dashboard', crumb: 'dashboard', parent: 'workspace.dashboards' },
  { id: 'workspace.metrics', path: `${W}/metrics`, level: 'workspace', section: 'metrics', title: 'app.pageTitles.metrics', crumb: 'metrics' },
  { id: 'workspace.semantic', path: `${W}/semantic-models`, level: 'workspace', section: 'semantic', title: 'app.pageTitles.semantic', crumb: 'semantic' },
  { id: 'workspace.subscriptions', path: `${W}/subscriptions`, level: 'workspace', section: 'subscriptions', title: 'app.pageTitles.subscriptions', crumb: 'subscriptions' },

  // Workspace-wide lists across every project (the sidebar lands here when no project can be picked for the user).
  { id: 'workspace.pipelines', path: `${W}/pipelines`, level: 'workspace', section: 'pipelines', title: 'app.pageTitles.pipelines', crumb: 'pipelines' },
  { id: 'workspace.reports', path: `${W}/reports`, level: 'workspace', section: 'reports', title: 'app.pageTitles.reports', crumb: 'reports' },
  { id: 'workspace.report', path: `${W}/reports/:reportId`, level: 'workspace', section: 'reports', title: 'app.pageTitles.report', crumb: 'report', parent: 'workspace.reports' },
  { id: 'workspace.orchestration', path: `${W}/orchestration`, level: 'workspace', section: 'workflows', title: 'app.pageTitles.orchestration', crumb: 'orchestration' },
  { id: 'workspace.orchestrationDetail', path: `${W}/orchestration/:pipelineId`, level: 'workspace', section: 'workflows', title: 'app.pageTitles.orchestrationDetail', crumb: 'orchestrationDetail', parent: 'workspace.orchestration' },
  { id: 'workspace.schedules', path: `${W}/schedules`, level: 'workspace', section: 'schedules', title: 'app.pageTitles.schedules', crumb: 'automation' },
  { id: 'workspace.templates', path: `${W}/templates`, level: 'workspace', section: 'templates', title: 'app.pageTitles.templates', crumb: 'templates' },
  { id: 'workspace.modelExtensions', path: `${W}/model-extensions`, level: 'workspace', section: 'modelExtensions', title: 'app.pageTitles.modelExtensions', crumb: 'modelExtensions' },
  { id: 'workspace.runs', path: `${W}/runs`, level: 'workspace', section: 'runs', title: 'app.pageTitles.runs', crumb: 'runs' },
  // Run-metric boards of code runs (formerly the orphan `/dashboards`; BI dashboards own that URL now).
  { id: 'workspace.runCharts', path: `${W}/runs/charts`, level: 'workspace', section: 'runs', title: 'app.pageTitles.runCharts', crumb: 'runCharts', parent: 'workspace.runs' },
  { id: 'workspace.runChart', path: `${W}/runs/charts/:dashId`, level: 'workspace', section: 'runs', title: 'app.pageTitles.runCharts', crumb: 'runChart', parent: 'workspace.runCharts' },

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
  { id: 'workspace.prepare', path: `${W}/prepare`, level: 'auto', section: 'prepare', title: 'app.pageTitles.prepareData', crumb: 'prepareData' },
  { id: 'workspace.prepareEdit', path: `${W}/prepare/:dataSourceId`, level: 'auto', section: 'prepare', title: 'app.pageTitles.prepareData', crumb: 'prepareData', parent: 'workspace.dataset' },
  { id: 'workspace.catalog', path: `${W}/catalog`, level: 'workspace', section: 'catalog', title: 'app.pageTitles.catalog', crumb: 'catalog' },
  { id: 'workspace.transforms', path: `${W}/transforms`, level: 'workspace', section: 'transforms', title: 'app.pageTitles.transforms', crumb: 'transforms' },
  { id: 'workspace.customers', path: `${W}/customers`, level: 'auto', section: 'customers', title: 'app.pageTitles.customers', crumb: 'customers' },
  { id: 'workspace.labeling', path: `${W}/labeling`, level: 'auto', section: 'labeling', title: 'app.pageTitles.labeling', crumb: 'labeling' },
  { id: 'workspace.labelingProject', path: `${W}/labeling/:projectId`, level: 'auto', section: 'labeling', title: 'app.pageTitles.labelingProject', crumb: 'labelingProject', parent: 'workspace.labeling' },
  { id: 'workspace.featureStore', path: `${W}/feature-store`, level: 'auto', section: 'featureStore', title: 'app.pageTitles.featureStore', crumb: 'featureStore' },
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

  // AI: the agentic engineer's own area (formerly tabs of Models and Settings).
  { id: 'workspace.llmEndpoints', path: `${W}/llm-endpoints`, level: 'workspace', section: 'llmEndpoints', title: 'app.pageTitles.llmEndpoints', crumb: 'llmEndpoints' },
  { id: 'workspace.prompts', path: `${W}/prompts`, level: 'workspace', section: 'prompts', title: 'app.pageTitles.prompts', crumb: 'prompts' },
  { id: 'workspace.traces', path: `${W}/traces`, level: 'workspace', section: 'traces', title: 'app.pageTitles.traces', crumb: 'traces' },
  { id: 'workspace.ragOps', path: `${W}/rag`, level: 'auto', section: 'rag', title: 'app.pageTitles.ragOps', crumb: 'ragOps' },
  { id: 'workspace.knowledge', path: `${W}/knowledge`, level: 'workspace', section: 'knowledge', title: 'app.pageTitles.knowledge', crumb: 'knowledge' },
  { id: 'workspace.agents', path: `${W}/agents`, level: 'workspace', section: 'agents', title: 'app.pageTitles.agents', crumb: 'agents' },
  { id: 'workspace.agent', path: `${W}/agents/:agentId`, level: 'workspace', section: 'agents', title: 'app.pageTitles.agent', crumb: 'agent', parent: 'workspace.agents' },
  { id: 'workspace.finetune', path: `${W}/finetune`, level: 'workspace', section: 'finetune', title: 'app.pageTitles.finetune', crumb: 'finetune' },

  // Models trained from code (training jobs) or imported: served on the workspace's machines.
  { id: 'workspace.modelPackages', path: `${W}/model-packages`, level: 'auto', section: 'modelPackages', title: 'app.pageTitles.modelPackages', crumb: 'modelPackages' },
  { id: 'workspace.modelPackage', path: `${W}/model-packages/:packageId`, level: 'auto', section: 'modelPackages', title: 'app.pageTitles.modelPackage', crumb: 'modelPackage', parent: 'workspace.modelPackages' },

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
  { id: 'workspace.costs', path: `${W}/costs`, level: 'workspace', section: 'costs', title: 'app.pageTitles.costs', crumb: 'costs' },

  // Settings hub: /settings/:settingsTab = the admin sections of `SETTINGS_SECTIONS`.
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

  // ── project level
  { id: 'project.overview', path: P, level: 'project', section: 'overview', title: 'app.pageTitles.project', crumb: 'overview' },
  { id: 'project.notebooks', path: `${P}/notebooks`, level: 'project', section: 'notebooks', title: 'app.pageTitles.notebooks', crumb: 'notebooks' },
  { id: 'project.notebook', path: `${P}/notebooks/:notebookId`, level: 'project', section: 'notebooks', title: 'app.pageTitles.notebooks', crumb: 'notebook', parent: 'project.notebooks' },
  { id: 'project.notebookLive', path: `${P}/notebooks/:notebookId/live`, level: 'project', section: 'notebooks', title: 'app.pageTitles.notebooks', crumb: 'notebook', parent: 'project.notebooks' },
  { id: 'workspace.notebookServers', path: `${W}/notebook-servers`, level: 'workspace', section: 'notebooks', title: 'app.pageTitles.notebookServers', crumb: 'notebookServers' },
  { id: 'project.analyses', path: `${P}/analyses`, level: 'project', section: 'analyses', title: 'app.pageTitles.analyses', crumb: 'analyses' },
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
  { id: 'project.optimization', path: `${P}/optimization`, level: 'project', section: 'optimization', title: 'app.pageTitles.optimization', crumb: 'optimization' },
  { id: 'project.optimizationStudy', path: `${P}/optimization/:studyId`, level: 'project', section: 'optimization', title: 'app.pageTitles.optimizationStudy', crumb: 'optimizationStudy', parent: 'project.optimization' },
  { id: 'project.trackingCompare', path: `${P}/tracking/compare`, level: 'project', section: 'runs', title: 'app.pageTitles.trackingCompare', crumb: 'trackingCompare', parent: 'project.runs' },
  // Training jobs: your own code on the workspace's machines.
  { id: 'project.trainingJobs', path: `${P}/training-jobs`, level: 'project', section: 'trainingJobs', title: 'app.pageTitles.trainingJobs', crumb: 'trainingJobs' },
  { id: 'project.trainingJobNew', path: `${P}/training-jobs/new`, level: 'project', section: 'trainingJobs', title: 'app.pageTitles.newTrainingJob', crumb: 'newTrainingJob', parent: 'project.trainingJobs' },
  { id: 'project.trainingJob', path: `${P}/training-jobs/:jobId`, level: 'project', section: 'trainingJobs', title: 'app.pageTitles.trainingJob', crumb: 'trainingJob', parent: 'project.trainingJobs' },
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

  // ── account (user menu)
  { id: 'account.profile', path: '/account', level: 'account', section: 'account', title: 'app.pageTitles.account', crumb: 'account' },
  { id: 'account.evidenceVerify', path: '/evidence/verify', level: 'account', section: 'account', title: 'app.pageTitles.evidenceVerify', crumb: 'evidenceVerify' },

  { id: 'account.device', path: '/device', level: 'account', section: 'account', title: 'app.pageTitles.deviceSignIn', crumb: 'deviceSignIn' },

  // ── platform admin (superusers, user menu)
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

/** Sidebar groups (U§5): each persona preset orders and opens them; nothing is hidden. */
export type NavGroupId = 'home' | 'data' | 'analyze' | 'build' | 'ai' | 'ship' | 'automate';

/** One item of the sidebar / mobile More sheet. */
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
   * `workspace`: workspace-wide.
   */
  scope: 'workspace' | 'project' | 'either';
  /** `project` scope: workspace-wide page used when no project can be resolved. */
  workspaceRouteId?: string;
  /**
   * The page arrives with an in-flight branch: the route renders a
   * placeholder until then (see `nav/areas.ts`). Shown with a "soon" badge.
   */
  placeholder?: boolean;
  /** Pages listed under the item (kept for compatibility; groups replace them). */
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

export interface NavGroupDef {
  id: NavGroupId;
  /** `nav:groups.*` label key. */
  label: NavGroupId;
  icon: LucideIcon;
  items: readonly NavItemDef[];
}

const ws = (section: NavSection, label: NavItemDef['label'], icon: LucideIcon, routeId: string, extra: Partial<NavItemDef> = {}): NavItemDef => ({
  section,
  label,
  icon,
  routeId,
  scope: 'workspace',
  ...extra,
});

/**
 * The sidebar: seven groups in a default order (persona presets reorder and
 * open/close them, `nav/personas.ts`). Every item is a real route; the ones
 * marked `placeholder` render a "coming with ..." page until their branch
 * merges, so they only need to swap the element in `App.tsx`.
 */
export const NAV_GROUPS: readonly NavGroupDef[] = [
  {
    id: 'home',
    label: 'home',
    icon: Home,
    items: [
      ws('home', 'home', Home, 'workspace.home'),
      ws('inbox', 'inbox', Inbox, 'workspace.inbox'),
      ws('requests', 'requests', Send, 'workspace.requests'),
    ],
  },
  {
    id: 'data',
    label: 'data',
    icon: Database,
    items: [
      { section: 'data', label: 'data', icon: Database, routeId: 'workspace.data', scope: 'either' },
      { section: 'prepare', label: 'prepare', icon: Wand2, routeId: 'workspace.prepare', scope: 'either' },
      ws('catalog', 'catalog', BookMarked, 'workspace.catalog'),
      ws('transforms', 'transforms', Shapes, 'workspace.transforms'),
      { section: 'featureStore', label: 'featureStore', icon: Layers, routeId: 'workspace.featureStore', scope: 'either' },
      { section: 'labeling', label: 'labeling', icon: Tag, routeId: 'workspace.labeling', scope: 'either' },
    ],
  },
  {
    id: 'analyze',
    label: 'analyze',
    icon: ChartPie,
    items: [
      ws('start', 'start', Lightbulb, 'workspace.start'),
      ws('queries', 'queries', TerminalSquare, 'workspace.queries'),
      ws('explore', 'explore', Compass, 'workspace.explore'),
      ws('science', 'science', FlaskConical, 'workspace.science'),
      ws('dashboards', 'dashboards', LayoutDashboard, 'workspace.dashboards'),
      ws('metrics', 'metrics', Sigma, 'workspace.metrics'),
      ws('semantic', 'semantic', Network, 'workspace.semantic'),
      ws('reports', 'reports', FileBarChart, 'workspace.reports'),
      ws('subscriptions', 'subscriptions', CalendarClock, 'workspace.subscriptions'),
      { section: 'customers', label: 'customers', icon: Users, routeId: 'workspace.customers', scope: 'either' },
    ],
  },
  {
    id: 'build',
    label: 'build',
    icon: Hammer,
    items: [
      ws('projects', 'projects', FolderKanban, 'workspace.projects'),
      { section: 'overview', label: 'overview', icon: BookOpen, routeId: 'project.overview', scope: 'project', workspaceRouteId: 'workspace.projects' },
      { section: 'notebooks', label: 'notebooks', icon: NotebookPen, routeId: 'project.notebooks', scope: 'project', workspaceRouteId: 'workspace.notebookServers' },
      { section: 'pipelines', label: 'pipelines', icon: Workflow, routeId: 'project.pipelines', scope: 'project', workspaceRouteId: 'workspace.pipelines' },
      { section: 'runs', label: 'runs', icon: Play, routeId: 'project.runs', scope: 'project', workspaceRouteId: 'workspace.runs' },
      { section: 'optimization', label: 'optimization', icon: SlidersHorizontal, routeId: 'project.optimization', scope: 'project', workspaceRouteId: 'workspace.runs' },
      { section: 'trainingJobs', label: 'trainingJobs', icon: FileCode2, routeId: 'project.trainingJobs', scope: 'project', workspaceRouteId: 'workspace.runs' },
      { section: 'analyses', label: 'analyses', icon: Beaker, routeId: 'project.analyses', scope: 'project', workspaceRouteId: 'workspace.projects' },
      ws('templates', 'templates', LayoutTemplate, 'workspace.templates'),
      ws('modelExtensions', 'modelExtensions', Puzzle, 'workspace.modelExtensions'),
    ],
  },
  {
    id: 'ai',
    label: 'ai',
    icon: Sparkles,
    items: [
      ws('llmEndpoints', 'llmEndpoints', Zap, 'workspace.llmEndpoints'),
      ws('prompts', 'prompts', ScrollText, 'workspace.prompts'),
      ws('traces', 'traces', ListChecks, 'workspace.traces'),
      { section: 'rag', label: 'rag', icon: Boxes, routeId: 'workspace.ragOps', scope: 'either' },
      ws('knowledge', 'knowledge', Library, 'workspace.knowledge'),
      ws('agents', 'agents', Bot, 'workspace.agents'),
      ws('finetune', 'finetune', Brain, 'workspace.finetune'),
    ],
  },
  {
    id: 'ship',
    label: 'ship',
    icon: Rocket,
    items: [
      { section: 'models', label: 'models', icon: Package, routeId: 'workspace.models', scope: 'either' },
      { section: 'modelPackages', label: 'modelPackages', icon: FlaskConical, routeId: 'workspace.modelPackages', scope: 'either' },
      { section: 'deployments', label: 'deployments', icon: Rocket, routeId: 'workspace.deployments', scope: 'either' },
      ws('costs', 'costs', Coins, 'workspace.costs'),
    ],
  },
  {
    id: 'automate',
    label: 'automate',
    icon: GitBranch,
    items: [
      ws('workflows', 'workflows', GitBranch, 'workspace.orchestration'),
      ws('schedules', 'schedules', CalendarClock, 'workspace.schedules'),
    ],
  },
];

/** Every sidebar item in the default group order (command palette, tests). */
export const MAIN_NAV: readonly NavItemDef[] = NAV_GROUPS.flatMap((g) => g.items);

/** Group of a section (`undefined` for settings / account / admin). */
export function groupOfSection(section: NavSection | null | undefined): NavGroupId | undefined {
  if (!section) return undefined;
  return NAV_GROUPS.find((g) => g.items.some((i) => i.section === section))?.id;
}

/** The group definition by id. */
export function navGroup(id: NavGroupId): NavGroupDef {
  return NAV_GROUPS.find((g) => g.id === id)!;
}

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

