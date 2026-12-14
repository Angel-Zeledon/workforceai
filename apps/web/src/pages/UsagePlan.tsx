/**
 * /workspaces/:wsId/billing — "Usage & limits".
 *
 * mymlflow is sold as a license, so there are no plans to pick. The hosted
 * app is one free evaluation account with every feature on and volume limits;
 * a self-hosted server runs without limits. This page shows each limit next
 * to the real usage and how to buy a license (sales e-mail and the license
 * page). Nothing here changes the account.
 */

import type { ComponentType } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  Activity,
  Boxes,
  Bot,
  Brain,
  CloudDownload,
  Building2,
  Cloud,
  Cpu,
  Network,
  Database,
  FileUp,
  FolderKanban,
  Gauge,
  Globe,
  HardDrive,
  Infinity as InfinityIcon,
  KeyRound,
  Plug,
  LayoutDashboard,
  Layers,
  Mail,
  Play,
  Radio,
  RotateCcw,
  Rocket,
  Server,
  Sparkles,
  Table2,
  Timer,
  Users,
  Wallet,
  Zap,
} from 'lucide-react';
import { billingApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { LICENSE_URL, SALES_EMAIL } from '@/config';
import type { UsageItem } from '@/api/types';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Card } from '@/components/ui/Card';
import { formatBytes, formatHours } from '@/pages/usagePlan.helpers';
import { ScaleLimitsCard } from '@/components/scale/ScaleLimitsCard';
import { formatInteger } from '@/i18n/format';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

function formatValue(value: number, unit: UsageItem['unit'], t: TFunction<'settings'>): string {
  if (unit === 'bytes') return formatBytes(value);
  if (unit === 'minutes') return t('usagePlan.minutes', { value: formatInteger(value) });
  if (unit === 'hours') return t('usagePlan.hours', { value: formatHours(value) });
  return formatInteger(value);
}

/** Translated meter label per usage key; the API label is the fallback. */
const USAGE_LABEL_KEYS = {
  datasets: 'usagePlan.usageLabels.datasets',
  storage: 'usagePlan.usageLabels.storage',
  concurrent_trials: 'usagePlan.usageLabels.concurrentTrials',
  members: 'usagePlan.usageLabels.members',
  projects: 'usagePlan.usageLabels.projects',
  deployments: 'usagePlan.usageLabels.deployments',
  training_minutes: 'usagePlan.usageLabels.trainingMinutes',
  endpoint_predictions: 'usagePlan.usageLabels.endpointPredictions',
  automl_runs_today: 'usagePlan.usageLabels.automlRunsToday',
  automl_minutes_today: 'usagePlan.usageLabels.automlMinutesToday',
  agency_clients: 'usagePlan.usageLabels.agencyClients',
  finetune_jobs: 'usagePlan.usageLabels.finetuneJobs',
  feature_views: 'usagePlan.usageLabels.featureViews',
  online_feature_rows: 'usagePlan.usageLabels.onlineFeatureRows',
  feature_stream_ingests: 'usagePlan.usageLabels.featureStreams',
  feature_transforms: 'usagePlan.usageLabels.featureTransforms',
  quarantined_rows: 'usagePlan.usageLabels.quarantinedRows',
  activity_events: 'usagePlan.usageLabels.activityEvents',
  inbox_routes: 'usagePlan.usageLabels.inboxRoutes',
  watches: 'usagePlan.usageLabels.watches',
  transform_models: 'usagePlan.usageLabels.transformModels',
  transform_runs_today: 'usagePlan.usageLabels.transformRunsToday',
  data_contracts: 'usagePlan.usageLabels.dataContracts',
  glossary_terms: 'usagePlan.usageLabels.glossaryTerms',
  catalog_llm_today: 'usagePlan.usageLabels.catalogLlmToday',
  dashboards: 'usagePlan.usageLabels.dashboards',
  dashboard_templates: 'usagePlan.usageLabels.dashboardTemplates',
  dashboard_exports: 'usagePlan.usageLabels.dashboardExports',
  saved_queries: 'usagePlan.usageLabels.savedQueries',
  traces: 'usagePlan.usageLabels.traces',
  training_jobs: 'usagePlan.usageLabels.trainingJobs',
  training_gpu_hours: 'usagePlan.usageLabels.trainingGpuHours',
  tracking_runs: 'usagePlan.usageLabels.trackingRuns',
  tracking_storage: 'usagePlan.usageLabels.trackingStorage',
  tracking_imports: 'usagePlan.usageLabels.trackingImports',
  model_uploads: 'usagePlan.usageLabels.modelUploads',
  serving_runtimes: 'usagePlan.usageLabels.servingRuntimes',
  stream_consumers: 'usagePlan.usageLabels.streamConsumers',
  deploy_targets: 'usagePlan.usageLabels.deployTargets',
  target_deployments: 'usagePlan.usageLabels.targetDeployments',
  online_evals: 'usagePlan.usageLabels.onlineEvals',
  reproductions: 'usagePlan.usageLabels.reproductions',
  cost_budgets: 'usagePlan.usageLabels.costBudgets',
  semantic_models: 'usagePlan.usageLabels.semanticModels',
  integration_connections: 'usagePlan.usageLabels.integrationConnections',
  connections: 'usagePlan.usageLabels.connections',
  compute_pools: 'usagePlan.usageLabels.computePools',
  pool_nodes: 'usagePlan.usageLabels.poolNodes',
  manual_links: 'usagePlan.usageLabels.manualLinks',
  rls_policies: 'usagePlan.usageLabels.rlsPolicies',
  embed_tokens: 'usagePlan.usageLabels.embedTokens',
  ai_agents: 'usagePlan.usageLabels.aiAgents',
  agent_runs_today: 'usagePlan.usageLabels.agentRunsToday',
  agent_triggers: 'usagePlan.usageLabels.agentTriggers',
  agent_publications: 'usagePlan.usageLabels.agentPublications',
  agent_memory_items: 'usagePlan.usageLabels.agentMemoryItems',
  open_requests: 'usagePlan.usageLabels.openRequests',
  materializations: 'usagePlan.usageLabels.materializations',
  rag_sources: 'usagePlan.usageLabels.ragSources',
  gateway_cache_entries: 'usagePlan.usageLabels.gatewayCacheEntries',
  fleet_actions_today: 'usagePlan.usageLabels.fleetActionsToday',
  runbooks: 'usagePlan.usageLabels.runbooks',
  breach_workflows: 'usagePlan.usageLabels.breachWorkflows',
  autoscale_policies: 'usagePlan.usageLabels.autoscalePolicies',
  pred_sinks: 'usagePlan.usageLabels.predSinks',
  pred_sink_rows_today: 'usagePlan.usageLabels.predSinkRows',
  access_groups: 'usagePlan.usageLabels.accessGroups',
  resource_grants: 'usagePlan.usageLabels.resourceGrants',
  collab_docs: 'usagePlan.usageLabels.collabDocs',
  collab_comments: 'usagePlan.usageLabels.collabComments',
} as const satisfies Record<UsageItem['key'], string>;

const USAGE_ICONS: Record<UsageItem['key'], ComponentType<{ className?: string }>> = {
  datasets: Database,
  storage: HardDrive,
  concurrent_trials: Activity,
  members: Users,
  projects: FolderKanban,
  deployments: Rocket,
  training_minutes: Timer,
  endpoint_predictions: Activity,
  automl_runs_today: Timer,
  automl_minutes_today: Timer,
  agency_clients: Building2,
  finetune_jobs: Sparkles,
  feature_views: Layers,
  online_feature_rows: Table2,
  feature_stream_ingests: Activity,
  feature_transforms: Layers,
  quarantined_rows: Table2,
  activity_events: Activity,
  inbox_routes: Radio,
  watches: Layers,
  transform_models: Layers,
  transform_runs_today: Activity,
  data_contracts: Table2,
  glossary_terms: Layers,
  catalog_llm_today: Activity,
  dashboards: LayoutDashboard,
  dashboard_templates: LayoutDashboard,
  dashboard_exports: LayoutDashboard,
  saved_queries: Database,
  traces: Activity,
  training_jobs: Cpu,
  training_gpu_hours: Gauge,
  tracking_runs: Activity,
  tracking_storage: HardDrive,
  tracking_imports: Activity,
  model_uploads: Activity,
  serving_runtimes: Server,
  stream_consumers: Radio,
  deploy_targets: Cloud,
  target_deployments: Rocket,
  online_evals: Activity,
  reproductions: RotateCcw,
  cost_budgets: Wallet,
  semantic_models: Boxes,
  integration_connections: KeyRound,
  connections: Plug,
  compute_pools: Server,
  pool_nodes: Cpu,
  manual_links: Network,
  rls_policies: KeyRound,
  embed_tokens: KeyRound,
  ai_agents: Bot,
  agent_runs_today: Play,
  agent_triggers: Zap,
  agent_publications: Globe,
  agent_memory_items: Brain,
  open_requests: Mail,
  materializations: Layers,
  rag_sources: CloudDownload,
  gateway_cache_entries: Database,
  fleet_actions_today: Zap,
  runbooks: Mail,
  breach_workflows: Zap,
  autoscale_policies: Gauge,
  pred_sinks: Database,
  pred_sink_rows_today: Database,
  access_groups: KeyRound,
  resource_grants: KeyRound,
  collab_docs: Users,
  collab_comments: Users,
};

const QUOTA_HELP = {
  datasets: 'workspace.quotaDatasets',
  storage: 'workspace.quotaStorage',
  concurrent_trials: 'workspace.quotaTrials',
  members: 'workspace.quotaMembers',
  projects: 'workspace.quotaProjects',
  deployments: 'workspace.quotaDeployments',
  training_minutes: 'workspace.quotaTrainingMinutes',
  endpoint_predictions: 'workspace.quotaPredictions',
  agency_clients: 'workspace.quotaClients',
  finetune_jobs: 'workspace.quotaFinetune',
  feature_views: 'workspace.quotaFeatureViews',
  online_feature_rows: 'workspace.quotaOnlineFeatureRows',
  feature_stream_ingests: 'workspace.quotaFeatureStreams',
  feature_transforms: 'workspace.quotaFeatureTransforms',
  quarantined_rows: 'workspace.quotaQuarantinedRows',
  activity_events: 'inbox.quotaEvents',
  inbox_routes: 'inbox.quotaRoutes',
  watches: 'inbox.quotaWatches',
  transform_models: 'transforms.quotaModels',
  transform_runs_today: 'transforms.quotaRunsToday',
  data_contracts: 'transforms.quotaContracts',
  glossary_terms: 'catalog.quotaTerms',
  catalog_llm_today: 'catalog.quotaLlm',
  dashboards: 'data.dashboardUsage',
  dashboard_templates: 'bidata.usageDashboardTemplates',
  dashboard_exports: 'bidata.usageDashboardExports',
  saved_queries: 'data.querySavedUsage',
  traces: 'workspace.quotaTraces',
  training_jobs: 'training.quotaTrainingJobs',
  training_gpu_hours: 'training.quotaGpuHours',
  tracking_runs: 'workspace.quotaTrackingRuns',
  tracking_storage: 'workspace.quotaTrackingStorage',
  tracking_imports: 'workspace.quotaTrackingImports',
  model_uploads: 'workspace.quotaModelUploads',
  serving_runtimes: 'workspace.quotaServingRuntimes',
  stream_consumers: 'workspace.quotaStreamConsumers',
  deploy_targets: 'workspace.quotaDeployTargets',
  target_deployments: 'workspace.quotaTargetDeployments',
  online_evals: 'workspace.quotaOnlineEvals',
  reproductions: 'workspace.quotaReproductions',
  cost_budgets: 'workspace.quotaBudgets',
  semantic_models: 'workspace.quotaSemanticModels',
  automl_runs_today: 'workspace.quotaAutomlRuns',
  automl_minutes_today: 'workspace.quotaAutomlMinutes',
  integration_connections: 'workspace.quotaIntegrations',
  connections: 'workspace.quotaConnections',
  compute_pools: 'workspace.quotaComputePools',
  pool_nodes: 'workspace.quotaPoolNodes',
  manual_links: 'entities.quotaManualLinks',
  rls_policies: 'workspace.quotaRlsPolicies',
  embed_tokens: 'workspace.quotaEmbedTokens',
  ai_agents: 'workspace.quotaAiAgents',
  agent_runs_today: 'workspace.quotaAgentRuns',
  agent_triggers: 'workspace.quotaAgentTriggers',
  agent_publications: 'workspace.quotaAgentPublications',
  agent_memory_items: 'workspace.quotaAgentMemory',
  open_requests: 'workspace.quotaOpenRequests',
  materializations: 'workspace.quotaMaterializations',
  rag_sources: 'workspace.quotaRagSources',
  gateway_cache_entries: 'workspace.quotaGatewayCache',
  fleet_actions_today: 'deploy.quotaFleetActions',
  runbooks: 'deploy.quotaRunbooks',
  breach_workflows: 'deploy.quotaBreachWorkflows',
  autoscale_policies: 'deploy.quotaAutoscalePolicies',
  pred_sinks: 'workspace.quotaPredSinks',
  pred_sink_rows_today: 'workspace.quotaPredSinkRows',
  access_groups: 'workspace.quotaAccessGroups',
  resource_grants: 'workspace.quotaResourceGrants',
  collab_docs: 'workspace.quotaCollabDocs',
  collab_comments: 'workspace.quotaCollabComments',
} as const satisfies Record<UsageItem['key'], HelpId>;

function meterTone(ratio: number): string {
  if (ratio >= 1) return 'bg-red-500';
  if (ratio >= 0.8) return 'bg-amber-500';
  return 'bg-accent-600';
}

function UsageMeter({ item }: { item: UsageItem }) {
  const { t } = useTranslation('settings');
  const Icon = USAGE_ICONS[item.key] ?? Activity;
  const labelKey = USAGE_LABEL_KEYS[item.key] as (typeof USAGE_LABEL_KEYS)[UsageItem['key']] | undefined;
  const label = labelKey ? t(labelKey) : item.label;
  const limited = item.max !== null;
  const ratio = limited ? (item.max === 0 ? 1 : item.current / (item.max as number)) : 0;
  const pct = Math.min(100, Math.round(ratio * 100));
  // Colour is not the only near-limit cue: a text badge and aria-valuetext.
  const level = !limited ? 'ok' : ratio >= 1 ? 'at' : ratio >= 0.8 ? 'near' : 'ok';
  const valueParams = limited
    ? {
        current: formatValue(item.current, item.unit, t),
        max: formatValue(item.max as number, item.unit, t),
      }
    : null;
  const help = QUOTA_HELP[item.key];
  return (
    <div className="rounded-xl border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2 text-sm font-medium text-ink-800 dark:text-ink-100">
          <Icon className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
          <span className="truncate">{label}</span>
          {help ? <HelpTip id={help} /> : null}
          {level === 'near' && <span className="pill-warn shrink-0">{t('usagePlan.nearLimit')}</span>}
          {level === 'at' && <span className="pill-danger shrink-0">{t('usagePlan.atLimit')}</span>}
        </div>
        <div className="shrink-0 text-sm tabular-nums text-ink-600 dark:text-ink-300">
          <span className="font-semibold text-ink-900 dark:text-ink-50">
            {formatValue(item.current, item.unit, t)}
          </span>
          {limited ? (
            <span> / {formatValue(item.max as number, item.unit, t)}</span>
          ) : (
            <span className="inline-flex items-center gap-1 pl-1 text-ink-500">
              <InfinityIcon className="h-3.5 w-3.5" aria-hidden />
              <span className="sr-only">{t('usagePlan.unlimited')}</span>
            </span>
          )}
        </div>
      </div>
      {limited ? (
        <div
          role="meter"
          aria-label={t('usagePlan.meterAria', { label })}
          aria-valuemin={0}
          aria-valuemax={item.max as number}
          aria-valuenow={item.current}
          aria-valuetext={
            valueParams
              ? level === 'at'
                ? t('usagePlan.meterValueAt', valueParams)
                : level === 'near'
                  ? t('usagePlan.meterValueNear', valueParams)
                  : t('usagePlan.meterValue', valueParams)
              : undefined
          }
          className="mt-3 h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
        >
          <div className={`h-full rounded-full ${meterTone(ratio)}`} style={{ width: `${pct}%` }} />
        </div>
      ) : (
        <p className="mt-2 text-xs text-ink-500">{t('usagePlan.noLimit')}</p>
      )}
      {item.period === 'day' ? (
        <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{t('usagePlan.perDay')}</p>
      ) : null}
      {item.period === 'month' ? (
        <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{t('usagePlan.perMonth')}</p>
      ) : item.period === 'day' ? (
        <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{t('usagePlan.perDay')}</p>
      ) : null}
    </div>
  );
}

/** How to buy a license: the same call to action the limit notice links to. */
export function LicenseCard({ salesEmail, licenseUrl }: { salesEmail?: string; licenseUrl?: string }) {
  const { t } = useTranslation('settings');
  const email = salesEmail || SALES_EMAIL;
  const url = licenseUrl || LICENSE_URL;
  return (
    <section
      aria-labelledby="license-heading"
      className="rounded-xl border border-accent-200 bg-accent-50/60 p-4 dark:border-accent-900 dark:bg-accent-950/30"
    >
      <h2
        id="license-heading"
        className="flex items-center gap-2 text-sm font-semibold text-ink-900 dark:text-ink-50"
      >
        <KeyRound className="h-4 w-4 text-accent-600" aria-hidden />
        {t('usagePlan.license.title')}
      </h2>
      <p className="mt-1 text-[13px] text-ink-700 dark:text-ink-300">{t('usagePlan.license.body')}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <a className="btn-primary" href={`mailto:${email}`}>
          <Mail className="h-4 w-4" aria-hidden />
          {t('usagePlan.license.buy')}
        </a>
        <a className="btn-secondary" href={url} target="_blank" rel="noreferrer">
          {t('usagePlan.license.page')}
        </a>
      </div>
      <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{email}</p>
    </section>
  );
}

export function UsagePlan() {
  const { t } = useTranslation('settings');
  const { wsId = '' } = useParams<{ wsId: string }>();

  const billing = useQuery({
    queryKey: ['billing', wsId],
    queryFn: () => billingApi.get(wsId),
    enabled: !!wsId,
  });

  const data = billing.data;
  const selfHosted = data?.plan === 'self_hosted';

  return (
    <div className="space-y-6">
      <SectionHeader
        help={<HelpTip id="workspace.plan" />}
        title={t('usagePlan.title')}
        description={selfHosted ? t('usagePlan.subtitleSelfHosted') : t('usagePlan.subtitle')}
      />

      {billing.isLoading ? <p className="text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</p> : null}
      {billing.error ? (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(billing.error)}
        </p>
      ) : null}

      {data ? (
        <>
          <Card
            header={
              <>
                <Server className="h-4 w-4 text-ink-500" aria-hidden />
                <span>{t('usagePlan.currentPlan')}</span>
              </>
            }
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-lg font-semibold text-ink-900 dark:text-ink-50">
                  {selfHosted ? t('usagePlan.selfHostedPlan') : t('usagePlan.evaluationPlan')}
                </p>
                <p className="mt-0.5 text-sm text-ink-500 dark:text-ink-400">
                  {selfHosted ? t('usagePlan.selfHostedBody') : t('usagePlan.evaluationBody')}
                </p>
              </div>
              {data.limits ? (
                <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-[13px]">
                  <dt className="flex items-center gap-1.5 text-ink-500">
                    <FileUp className="h-3.5 w-3.5" aria-hidden />
                    {t('usagePlan.maxDatasetSize')}
                  </dt>
                  <dd className="text-right font-medium text-ink-900 tabular-nums dark:text-ink-50">
                    {data.limits.max_dataset_bytes === null
                      ? t('usagePlan.unlimited')
                      : formatBytes(data.limits.max_dataset_bytes)}
                  </dd>
                  <dt className="flex items-center gap-1.5 text-ink-500">
                    <Cpu className="h-3.5 w-3.5" aria-hidden />
                    {t('usagePlan.gpuTraining')}
                  </dt>
                  <dd className="text-right font-medium text-ink-900 dark:text-ink-50">
                    {t('usagePlan.cpuOnly')}
                  </dd>
                  {data.limits.max_forecast_series ? (
                    <>
                      <dt className="flex items-center gap-1.5 text-ink-500">
                        <Activity className="h-3.5 w-3.5" aria-hidden />
                        {t('usagePlan.forecastSeries')}
                      </dt>
                      <dd className="text-right font-medium text-ink-900 tabular-nums dark:text-ink-50">
                        {formatInteger(data.limits.max_forecast_series)}
                      </dd>
                    </>
                  ) : null}
                </dl>
              ) : null}
            </div>
          </Card>

          <section aria-labelledby="usage-heading" className="space-y-3">
            <div className="flex items-center gap-1.5">
              <h2 id="usage-heading" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
                {t('usagePlan.usageHeading')}
              </h2>
              <HelpTip id="workspace.usage" />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {data.usage.map((item) => (
                <UsageMeter key={item.key} item={item} />
              ))}
            </div>
            <p className="text-xs text-ink-500 dark:text-ink-400">
              {t('usagePlan.usageFootnote', {
                datasetBytes: formatBytes(data.dataset_bytes),
                artifactBytes: formatBytes(data.artifact_bytes),
              })}
              {data.storage_shared ? ` ${t('usagePlan.storageShared')}` : null}
            </p>
          </section>

          <ScaleLimitsCard wsId={wsId} />

          {!selfHosted ? <LicenseCard salesEmail={data.sales_email} licenseUrl={data.license_url} /> : null}
        </>
      ) : null}
    </div>
  );
}
