/**
 * Page names for `document.title`, by route pattern. Mirrors `App.tsx`.
 */
import { matchPath } from 'react-router-dom';
import type { en } from '@/i18n/resources';

type TitleKey = `app.pageTitles.${keyof typeof en.common.app.pageTitles & string}`;

const W = '/workspaces/:wsId';
const P = `${W}/projects/:projectId`;

/** Route pattern -> page name for `document.title`. Mirrors `App.tsx`. */
export const ROUTE_TITLES: ReadonlyArray<readonly [string, TitleKey]> = [
  ['/', 'app.pageTitles.workspaces'],
  ['/login', 'app.pageTitles.signIn'],
  ['/signup', 'app.pageTitles.signUp'],
  ['/setup', 'app.pageTitles.setup'],
  ['/forgot-password', 'app.pageTitles.forgotPassword'],
  ['/reset-password', 'app.pageTitles.resetPassword'],
  ['/legal/terms', 'app.pageTitles.terms'],
  ['/legal/privacy', 'app.pageTitles.privacy'],
  ['/legal/cookies', 'app.pageTitles.cookies'],
  ['/workspaces/:id', 'app.pageTitles.workspace'],
  [P, 'app.pageTitles.project'],
  [`${P}/experiments/new`, 'app.pageTitles.newExperiment'],
  [`${P}/experiments/:experimentId`, 'app.pageTitles.experiment'],
  [`${P}/pipeline-studio`, 'app.pageTitles.pipelines'],
  [`${P}/pipeline-studio/:specId`, 'app.pageTitles.pipelineEditor'],
  [`${P}/notebooks`, 'app.pageTitles.notebooks'],
  [`${P}/analyses`, 'app.pageTitles.analyses'],
  ['/runs/:runId', 'app.pageTitles.run'],
  ['/runs/:runId/results', 'app.pageTitles.runResults'],
  ['/runs/:runId/trials/:trialId', 'app.pageTitles.trial'],
  ['/runs/:runId/compare', 'app.pageTitles.compareTrials'],
  ['/runs/:runId/model-card', 'app.pageTitles.modelCard'],
  ['/runs/:runId/forecast', 'app.pageTitles.forecast'],
  [`${W}/home`, 'app.pageTitles.dashboard'],
  [`${W}/datasets`, 'app.pageTitles.datasets'],
  [`${W}/datasets/:dataSourceId`, 'app.pageTitles.dataset'],
  [`${W}/datasets/:dataSourceId/profile`, 'app.pageTitles.dataProfile'],
  [`${W}/drift`, 'app.pageTitles.drift'],
  [`${W}/deployments`, 'app.pageTitles.deployments'],
  ['/deployments/:deploymentId', 'app.pageTitles.deployment'],
  [`${W}/llm`, 'app.pageTitles.llm'],
  [`${W}/members`, 'app.pageTitles.members'],
  [`${W}/admin`, 'app.pageTitles.workspaceSettings'],
  [`${W}/admin/integrations`, 'app.pageTitles.integrations'],
  [`${W}/billing`, 'app.pageTitles.usagePlan'],
  [`${W}/schedules`, 'app.pageTitles.schedules'],
  [`${W}/use-cases`, 'app.pageTitles.useCases'],
  [`${W}/templates`, 'app.pageTitles.templates'],
  [`${W}/webhooks`, 'app.pageTitles.webhooks'],
  [`${W}/models`, 'app.pageTitles.models'],
  [`${W}/models/:modelId`, 'app.pageTitles.model'],
  [`${W}/monitoring`, 'app.pageTitles.monitoring'],
  [`${W}/approvals`, 'app.pageTitles.approvals'],
  [`${W}/lineage`, 'app.pageTitles.lineage'],
  [`${W}/secrets`, 'app.pageTitles.secrets'],
  [`${W}/connections`, 'app.pageTitles.connections'],
  [`${W}/git`, 'app.pageTitles.git'],
  ['/account', 'app.pageTitles.account'],
  ['/account/api-keys', 'app.pageTitles.apiKeys'],
  ['/admin/audit', 'app.pageTitles.auditLog'],
  ['/admin/users', 'app.pageTitles.platformUsers'],
  ['/admin/queues', 'app.pageTitles.queues'],
];

/** The title key for a pathname; unknown paths are the 404 page. */
export function titleKeyFor(pathname: string): TitleKey {
  for (const [pattern, key] of ROUTE_TITLES) {
    if (matchPath({ path: pattern, end: true }, pathname)) return key;
  }
  return 'app.pageTitles.notFound';
}
