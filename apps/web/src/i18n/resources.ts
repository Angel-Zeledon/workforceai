/**
 * Bundled translation catalogues: one JSON file per namespace and language
 * under `locales/<lang>/<ns>.json`.
 *
 * Every namespace is registered here up front (empty ones included) so the
 * per-page-group extraction work only ever edits its own JSON files. The
 * `help/<area>.json` (the "?" definitions, see `HelpTip`) are joined into one
 * `help` namespace so each area edits its own file. The
 * English files are the source of truth for the key set and for the typed
 * `t()` keys (see `i18next.d.ts`); `es` must mirror them (enforced by
 * `catalogues.test.ts`).
 */
import type { ResourceKey } from 'i18next';
import enAccess from '@/i18n/locales/en/access.json';
import enAccount from '@/i18n/locales/en/account.json';
import enAdmin from '@/i18n/locales/en/admin.json';
import enAuth from '@/i18n/locales/en/auth.json';
import enAutomation from '@/i18n/locales/en/automation.json';
import enAutoml from '@/i18n/locales/en/automl.json';
import enCommon from '@/i18n/locales/en/common.json';
import enConnectors from '@/i18n/locales/en/connectors.json';
import enDashboards from '@/i18n/locales/en/dashboards.json';
import enDashboardsDepth from '@/i18n/locales/en/dashboardsDepth.json';
import enData from '@/i18n/locales/en/data.json';
import enDeploy from '@/i18n/locales/en/deploy.json';
import enEntities from '@/i18n/locales/en/entities.json';
import enErrors from '@/i18n/locales/en/errors.json';
import enExperiments from '@/i18n/locales/en/experiments.json';
import enGenai from '@/i18n/locales/en/genai.json';
import enHpo from '@/i18n/locales/en/hpo.json';
import enImages from '@/i18n/locales/en/images.json';
import enInbox from '@/i18n/locales/en/inbox.json';
import enOnboarding from '@/i18n/locales/en/onboarding.json';
import enScience from '@/i18n/locales/en/science.json';
import enText from '@/i18n/locales/en/text.json';
import enTraining from '@/i18n/locales/en/training.json';
import enHelpAccount from '@/i18n/locales/en/help/account.json';
import enHelpAnalysis from '@/i18n/locales/en/help/analysis.json';
import enHelpPlatform from '@/i18n/locales/en/help/platform.json';
import enCatalog from '@/i18n/locales/en/catalog.json';
import enHelpCatalog from '@/i18n/locales/en/help/catalog.json';
import enTransforms from '@/i18n/locales/en/transforms.json';
import enRestgaps from '@/i18n/locales/en/restgaps.json';
import enHelpTransforms from '@/i18n/locales/en/help/transforms.json';
import enHelpAutoml from '@/i18n/locales/en/help/automl.json';
import enHelpConnectors from '@/i18n/locales/en/help/connectors.json';
import enHelpBidash from '@/i18n/locales/en/help/bidash.json';
import enHelpBisem from '@/i18n/locales/en/help/bisem.json';
import enHelpBidata from '@/i18n/locales/en/help/bidata.json';
import enHelpData from '@/i18n/locales/en/help/data.json';
import enHelpInbox from '@/i18n/locales/en/help/inbox.json';
import enHelpOnboarding from '@/i18n/locales/en/help/onboarding.json';
import enHelpScience from '@/i18n/locales/en/help/science.json';
import enHelpDeploy from '@/i18n/locales/en/help/deploy.json';
import enHelpEntities from '@/i18n/locales/en/help/entities.json';
import enHelpRagops from '@/i18n/locales/en/help/ragops.json';
import enHelpRuns from '@/i18n/locales/en/help/runs.json';
import enHelpStudio from '@/i18n/locales/en/help/studio.json';
import enHelpTerms from '@/i18n/locales/en/help/terms.json';
import enHelpValreport from '@/i18n/locales/en/help/valreport.json';
import enHelpTraining from '@/i18n/locales/en/help/training.json';
import enHelpWorkspace from '@/i18n/locales/en/help/workspace.json';
import enLlm from '@/i18n/locales/en/llm.json';
import enModels from '@/i18n/locales/en/models.json';
import enMonitoring from '@/i18n/locales/en/monitoring.json';
import enModelmonitor from '@/i18n/locales/en/modelmonitor.json';
import enNbservers from '@/i18n/locales/en/nbservers.json';
import enNav from '@/i18n/locales/en/nav.json';
import enHome from '@/i18n/locales/en/home.json';
import enBoards from '@/i18n/locales/en/boards.json';
import enQueries from '@/i18n/locales/en/queries.json';
import enExplore from '@/i18n/locales/en/explore.json';
import enPredsink from '@/i18n/locales/en/predsink.json';
import enReports from '@/i18n/locales/en/reports.json';
import enRequests from '@/i18n/locales/en/requests.json';
import enRagops from '@/i18n/locales/en/ragops.json';
import enRai from '@/i18n/locales/en/rai.json';
import enRuns from '@/i18n/locales/en/runs.json';
import enSettings from '@/i18n/locales/en/settings.json';
import enStudio from '@/i18n/locales/en/studio.json';
import enValreport from '@/i18n/locales/en/valreport.json';
import enTracking from '@/i18n/locales/en/tracking.json';
import enWorkspaces from '@/i18n/locales/en/workspaces.json';
import esAccess from '@/i18n/locales/es/access.json';
import esAccount from '@/i18n/locales/es/account.json';
import esAdmin from '@/i18n/locales/es/admin.json';
import esAuth from '@/i18n/locales/es/auth.json';
import esAutomation from '@/i18n/locales/es/automation.json';
import esAutoml from '@/i18n/locales/es/automl.json';
import esCommon from '@/i18n/locales/es/common.json';
import esConnectors from '@/i18n/locales/es/connectors.json';
import esDashboards from '@/i18n/locales/es/dashboards.json';
import esDashboardsDepth from '@/i18n/locales/es/dashboardsDepth.json';
import esData from '@/i18n/locales/es/data.json';
import esDeploy from '@/i18n/locales/es/deploy.json';
import esEntities from '@/i18n/locales/es/entities.json';
import esErrors from '@/i18n/locales/es/errors.json';
import esExperiments from '@/i18n/locales/es/experiments.json';
import esGenai from '@/i18n/locales/es/genai.json';
import esHpo from '@/i18n/locales/es/hpo.json';
import esImages from '@/i18n/locales/es/images.json';
import esInbox from '@/i18n/locales/es/inbox.json';
import esOnboarding from '@/i18n/locales/es/onboarding.json';
import esScience from '@/i18n/locales/es/science.json';
import esText from '@/i18n/locales/es/text.json';
import esTraining from '@/i18n/locales/es/training.json';
import esHelpAccount from '@/i18n/locales/es/help/account.json';
import esHelpAnalysis from '@/i18n/locales/es/help/analysis.json';
import esHelpPlatform from '@/i18n/locales/es/help/platform.json';
import esCatalog from '@/i18n/locales/es/catalog.json';
import esHelpCatalog from '@/i18n/locales/es/help/catalog.json';
import esTransforms from '@/i18n/locales/es/transforms.json';
import esRestgaps from '@/i18n/locales/es/restgaps.json';
import esHelpTransforms from '@/i18n/locales/es/help/transforms.json';
import esHelpAutoml from '@/i18n/locales/es/help/automl.json';
import esHelpConnectors from '@/i18n/locales/es/help/connectors.json';
import esHelpBidash from '@/i18n/locales/es/help/bidash.json';
import esHelpBisem from '@/i18n/locales/es/help/bisem.json';
import esHelpBidata from '@/i18n/locales/es/help/bidata.json';
import esHelpData from '@/i18n/locales/es/help/data.json';
import esHelpInbox from '@/i18n/locales/es/help/inbox.json';
import esHelpOnboarding from '@/i18n/locales/es/help/onboarding.json';
import esHelpScience from '@/i18n/locales/es/help/science.json';
import esHelpDeploy from '@/i18n/locales/es/help/deploy.json';
import esHelpEntities from '@/i18n/locales/es/help/entities.json';
import esHelpRagops from '@/i18n/locales/es/help/ragops.json';
import esHelpRuns from '@/i18n/locales/es/help/runs.json';
import esHelpStudio from '@/i18n/locales/es/help/studio.json';
import esHelpTerms from '@/i18n/locales/es/help/terms.json';
import esHelpValreport from '@/i18n/locales/es/help/valreport.json';
import esHelpTraining from '@/i18n/locales/es/help/training.json';
import esHelpWorkspace from '@/i18n/locales/es/help/workspace.json';
import esLlm from '@/i18n/locales/es/llm.json';
import esModels from '@/i18n/locales/es/models.json';
import esMonitoring from '@/i18n/locales/es/monitoring.json';
import esModelmonitor from '@/i18n/locales/es/modelmonitor.json';
import esNbservers from '@/i18n/locales/es/nbservers.json';
import esNav from '@/i18n/locales/es/nav.json';
import esHome from '@/i18n/locales/es/home.json';
import esBoards from '@/i18n/locales/es/boards.json';
import esQueries from '@/i18n/locales/es/queries.json';
import esExplore from '@/i18n/locales/es/explore.json';
import esPredsink from '@/i18n/locales/es/predsink.json';
import esReports from '@/i18n/locales/es/reports.json';
import esRequests from '@/i18n/locales/es/requests.json';
import esRagops from '@/i18n/locales/es/ragops.json';
import esRai from '@/i18n/locales/es/rai.json';
import esRuns from '@/i18n/locales/es/runs.json';
import esSettings from '@/i18n/locales/es/settings.json';
import esStudio from '@/i18n/locales/es/studio.json';
import esValreport from '@/i18n/locales/es/valreport.json';
import esTracking from '@/i18n/locales/es/tracking.json';
import esWorkspaces from '@/i18n/locales/es/workspaces.json';

export const en = {
  common: enCommon,
  errors: enErrors,
  nav: enNav,
  home: enHome,
  queries: enQueries,
  nbservers: enNbservers,
  auth: enAuth,
  access: enAccess,
  account: enAccount,
  workspaces: enWorkspaces,
  data: enData,
  connectors: enConnectors,
  dashboards: enDashboards,
  dashboardsDepth: enDashboardsDepth,
  images: enImages,
  inbox: enInbox,
  onboarding: enOnboarding,
  science: enScience,
  text: enText,
  studio: enStudio,
  tracking: enTracking,
  experiments: enExperiments,
  runs: enRuns,
  reports: enReports,
  requests: enRequests,
  predsink: enPredsink,
  boards: enBoards,
  explore: enExplore,
  models: enModels,
  llm: enLlm,
  genai: enGenai,
  deploy: enDeploy,
  entities: enEntities,
  hpo: enHpo,
  monitoring: enMonitoring,
  modelmonitor: enModelmonitor,
  rai: enRai,
  ragops: enRagops,
  automation: enAutomation,
  automl: enAutoml,
  settings: enSettings,
  admin: enAdmin,
  valreport: enValreport,
  training: enTraining,
  transforms: enTransforms,
  catalog: enCatalog,
  restgaps: enRestgaps,
  help: {
    account: enHelpAccount,
    analysis: enHelpAnalysis,
    platform: enHelpPlatform,
    automl: enHelpAutoml,
    connectors: enHelpConnectors,
    bidash: enHelpBidash,
    bisem: enHelpBisem,
    bidata: enHelpBidata,
    data: enHelpData,
    inbox: enHelpInbox,
    onboarding: enHelpOnboarding,
    science: enHelpScience,
    deploy: enHelpDeploy,
    entities: enHelpEntities,
    ragops: enHelpRagops,
    runs: enHelpRuns,
    studio: enHelpStudio,
    terms: enHelpTerms,
    valreport: enHelpValreport,
    training: enHelpTraining,
    transforms: enHelpTransforms,
    catalog: enHelpCatalog,
    workspace: enHelpWorkspace,
  },
} as const;

export type Namespace = keyof typeof en;

export const es: Record<Namespace, ResourceKey> = {
  common: esCommon,
  errors: esErrors,
  nav: esNav,
  home: esHome,
  queries: esQueries,
  nbservers: esNbservers,
  auth: esAuth,
  access: esAccess,
  account: esAccount,
  workspaces: esWorkspaces,
  data: esData,
  connectors: esConnectors,
  dashboards: esDashboards,
  dashboardsDepth: esDashboardsDepth,
  images: esImages,
  inbox: esInbox,
  onboarding: esOnboarding,
  science: esScience,
  text: esText,
  studio: esStudio,
  tracking: esTracking,
  experiments: esExperiments,
  runs: esRuns,
  reports: esReports,
  requests: esRequests,
  predsink: esPredsink,
  boards: esBoards,
  explore: esExplore,
  models: esModels,
  llm: esLlm,
  genai: esGenai,
  deploy: esDeploy,
  entities: esEntities,
  hpo: esHpo,
  monitoring: esMonitoring,
  modelmonitor: esModelmonitor,
  rai: esRai,
  ragops: esRagops,
  automation: esAutomation,
  automl: esAutoml,
  settings: esSettings,
  admin: esAdmin,
  valreport: esValreport,
  training: esTraining,
  transforms: esTransforms,
  catalog: esCatalog,
  restgaps: esRestgaps,
  help: {
    account: esHelpAccount,
    analysis: esHelpAnalysis,
    platform: esHelpPlatform,
    automl: esHelpAutoml,
    connectors: esHelpConnectors,
    bidash: esHelpBidash,
    bisem: esHelpBisem,
    bidata: esHelpBidata,
    data: esHelpData,
    inbox: esHelpInbox,
    onboarding: esHelpOnboarding,
    science: esHelpScience,
    deploy: esHelpDeploy,
    entities: esHelpEntities,
    ragops: esHelpRagops,
    runs: esHelpRuns,
    studio: esHelpStudio,
    terms: esHelpTerms,
    valreport: esHelpValreport,
    training: esHelpTraining,
    transforms: esHelpTransforms,
    catalog: esHelpCatalog,
    workspace: esHelpWorkspace,
  },
};

export const NAMESPACES = Object.keys(en) as Namespace[];

export const resources = { en, es } as const;
