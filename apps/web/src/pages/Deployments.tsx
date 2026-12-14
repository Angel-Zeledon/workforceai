/**
 * /workspaces/:wsId/deployments — workspace-level deployments list.
 *
 * Tabs: Endpoints (the list), Fleet (every endpoint with SLO, budget, drift, cost; batch actions) and Health (alert rules, metrics and drift,
 * formerly the /monitoring and /drift pages).
 *
 * Shows every active / paused / archived deployment in the workspace, with
 * at-a-glance p50 / p95 latency, inference count, and error count.
 */

import { WithHelp } from '@/components/ui/HelpTip';
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';
import { useUrlState } from '@/nav/useUrlState';
import { useUrlTab } from '@/nav/useUrlTab';
import { Tabs } from '@/components/ui/Tabs';
import { DriftBody } from '@/components/monitoring/DriftBody';
import { MonitoringBody } from '@/components/monitoring/MonitoringBody';
import { RecommendersBody } from '@/components/recsys/RecommendersBody';
import { EmbeddingDriftSection } from '@/components/fleet/EmbeddingDriftSection';
import { FleetTab } from '@/components/fleet/FleetTab';
import { deploymentsApi, pipelinesApi } from '@/api/endpoints';
import type { ModelIdentity } from '@/api/types';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { ChevronRight, Rocket, Search } from 'lucide-react';
import { authLabel, formatLatency, statusLabel, statusTone } from '@/components/deploy/deploymentStatus';
import { PendingApprovalsCard } from '@/components/deploy/ApprovalsPanel';
import { StatusChip } from '@/components/deploy/StatusChip';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { PageTour } from '@/components/onboarding/PageTour';
import { EmptyNext } from '@/components/onboarding/EmptyNext';

const TH = 'px-3.5 py-2 text-left text-[11.5px] font-medium';

export function Deployments() {
  const { t } = useTranslation('deploy');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { params, patch, page: rawPage, setPage } = useUrlState();
  const search = params.get('q') ?? '';
  const project = params.get('project');
  // Keep the project (and its flow bar) when moving on to its models.
  const modelsPath = `/workspaces/${wsId}/models${project ? `?project=${encodeURIComponent(project)}` : ''}`;

  const tab = useUrlTab({
    tabs: [
      { value: 'endpoints', label: t('deployments.tabs.endpoints') },
      { value: 'fleet', label: t('deployments.tabs.fleet') },
      { value: 'health', label: t('deployments.tabs.health') },
      { value: 'recommender', label: t('deployments.tabs.recommender') },
    ],
    'aria-label': t('deployments.tabs.label'),
  });

  const deployments = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
    // Latency metrics update on every /predict; a 5 s poll keeps them alive-ish.
    // Only while the list is on screen: TanStack does not poll a hidden tab
    // (refetchIntervalInBackground is off), and the Health tab does not need it.
    refetchInterval: tab.value === 'endpoints' ? 5000 : false,
  });
  // One call names every deployment's model ("iris-rf v3") instead of a
  // request per row; the list is cached and shared with the Models pages.
  const pipelines = useQuery({
    queryKey: ['pipelines', 'by-workspace', wsId],
    queryFn: () => pipelinesApi.list(wsId),
    enabled: !!wsId,
    staleTime: 60_000,
  });
  const modelLabel = useMemo(() => {
    const m = new Map<string, string>();
    for (const p of pipelines.data ?? []) m.set(p.id, `${p.name} v${p.version}`);
    return (pipelineId: string | null, model?: ModelIdentity | null) =>
      model ? modelSummary(t, model) : pipelineId ? (m.get(pipelineId) ?? null) : null;
  }, [pipelines.data, t]);
  const needle = search.trim().toLowerCase();
  const rows = useMemo(
    () =>
      (deployments.data ?? []).filter(
        (d) =>
          !needle ||
          d.endpoint_slug.toLowerCase().includes(needle) ||
          (modelLabel(d.pipeline_id, d.model) ?? '').toLowerCase().includes(needle),
      ),
    [deployments.data, needle, modelLabel],
  );
  const page = clampPage(rawPage, rows.length);

  return (
    <div className="space-y-5">
      <PageHeader
        title={<WithHelp id="deploy.deployment">{t('deployments.title')}</WithHelp>}
        meta={<span>{t('deployments.subtitle')}</span>}
        primary={{ label: t('deployments.deployModel'), icon: Rocket, to: modelsPath }}
        tabs={<Tabs {...tab.tabsProps} />}
      />
      <PageTour id="deployments" />

      <div {...tab.panelProps}>
        {tab.value === 'recommender' ? (
          <RecommendersBody wsId={wsId} />
        ) : tab.value === 'fleet' ? (
          <FleetTab wsId={wsId} />
        ) : tab.value === 'health' ? (
          <div className="space-y-8">
            <MonitoringBody wsId={wsId} />
            <DriftBody wsId={wsId} />
            <EmbeddingDriftSection wsId={wsId} />
          </div>
        ) : (
          <>
            <PendingApprovalsCard workspaceId={wsId} />

      {deployments.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {deployments.error && !deployments.data && (
        <RetryErrorCard
          title={t('deployments.loadError')}
          error={deployments.error}
          onRetry={() => void deployments.refetch()}
        />
      )}

      {deployments.data && deployments.data.length === 0 && (
        <EmptyState
          icon={Rocket}
          title={t('deployments.emptyTitle')}
          description={t('deployments.emptyBody')}
          nextStep={{ label: t('deployments.emptyNextStep'), to: `/workspaces/${wsId}` }}
          extra={<EmptyNext wsId={wsId} />}
          action={{ label: t('deployments.emptyAction'), to: modelsPath }}
        />
      )}

      {deployments.data && deployments.data.length > 0 && (
        <div className="relative max-w-sm">
          <Search
            className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400"
            aria-hidden
          />
          <input
            type="search"
            className="input pl-8"
            value={search}
            onChange={(e) => patch({ q: e.target.value, page: null })}
            placeholder={t('deployments.searchPlaceholder')}
            aria-label={t('deployments.searchAria')}
          />
        </div>
      )}
      {deployments.data && deployments.data.length > 0 && rows.length === 0 && (
        <p className="text-sm text-ink-500">{t('deployments.noMatches', { query: search.trim() })}</p>
      )}

      {rows.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
          {/* Phones: one compact row per deployment. */}
          <ul className="divide-y divide-[#f1f1f3] sm:hidden dark:divide-ink-800" aria-label={t('deployments.listAria')}>
            {paginate(rows, page).map((d) => (
              <li key={d.id}>
                <Link
                  to={`/deployments/${d.id}`}
                  className="flex items-center gap-3 px-3.5 py-3 hover:bg-ink-50 dark:hover:bg-ink-800/40"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-mono text-[13px] text-accent-600 dark:text-accent-400">
                        {d.endpoint_slug}
                      </span>
                      <StatusChip tone={statusTone(d.status)} className="shrink-0">{statusLabel(t, d.status)}</StatusChip>
                    </div>
                    {modelLabel(d.pipeline_id, d.model) && (
                      <p className="mt-0.5 truncate text-[12px] text-ink-600 dark:text-ink-300">
                        {modelLabel(d.pipeline_id, d.model)}
                      </p>
                    )}
                    <p className="mt-0.5 text-[12px] text-ink-500">
                      {t('deployments.rowPredictions', {
                        count: d.inference_count,
                        formatted: formatInteger(d.inference_count),
                      })}
                      {d.error_count > 0 && (
                        <span className="text-danger-700 dark:text-danger-500">
                          {' '}
                          ·{' '}
                          {t('deployments.rowErrors', {
                            count: d.error_count,
                            formatted: formatInteger(d.error_count),
                          })}
                        </span>
                      )}
                      {' '}·{' '}
                      {t('deployments.rowP95', { latency: formatLatency(t, d.p95_latency_ms) })}
                    </p>
                  </div>
                  <ChevronRight className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>

          <div className="hidden overflow-x-auto sm:block">
            <table className="w-full text-[13px]">
              <thead className="border-b border-[#ececef] text-ink-500 dark:border-ink-800">
                <tr>
                  <th className={TH}><WithHelp id="deploy.endpoint">{t('deployments.colEndpoint')}</WithHelp></th>
                  <th className={TH}>{t('deployments.colModel')}</th>
                  <th className={TH}><WithHelp id="deploy.status">{t('fields.status', { ns: 'common' })}</WithHelp></th>
                  <th className={TH}><WithHelp id="deploy.accessMode">{t('deployments.colAccess')}</WithHelp></th>
                  <th className={`${TH} text-right`}>{t('deployments.colPredictions')}</th>
                  <th className={`${TH} text-right`}><WithHelp id="deploy.errorsCount">{t('deployments.colErrors')}</WithHelp></th>
                  <th className={`${TH} text-right`}><WithHelp id="deploy.latencyP50">{t('deployments.colP50')}</WithHelp></th>
                  <th className={`${TH} text-right`}><WithHelp id="deploy.latencyP95">{t('deployments.colP95')}</WithHelp></th>
                  <th className={TH}>{t('deployments.colLastPrediction')}</th>
                </tr>
              </thead>
              <tbody className="text-ink-800 dark:text-ink-100">
                {paginate(rows, page).map((d) => (
                  <tr
                    key={d.id}
                    className="border-t border-[#f1f1f3] transition-colors first:border-t-0 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-800/40"
                  >
                    <td className="px-3.5 py-2">
                      <Link
                        to={`/deployments/${d.id}`}
                        className="font-mono text-[12.5px] text-accent-600 hover:underline dark:text-accent-400"
                      >
                        {d.endpoint_slug}
                      </Link>
                    </td>
                    <td className="max-w-[14rem] truncate px-3.5 py-2 text-[12.5px] text-ink-700 dark:text-ink-200">
                      {modelLabel(d.pipeline_id, d.model) ?? '-'}
                    </td>
                    <td className="px-3.5 py-2">
                      <StatusChip tone={statusTone(d.status)}>{statusLabel(t, d.status)}</StatusChip>
                    </td>
                    <td className="px-3.5 py-2 text-[12.5px] text-ink-600 dark:text-ink-300">
                      {authLabel(t, d.auth_mode)}
                    </td>
                    <td className="px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums">
                      {formatInteger(d.inference_count)}
                    </td>
                    <td
                      className={`px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums ${
                        d.error_count > 0 ? 'font-medium text-danger-700 dark:text-danger-500' : ''
                      }`}
                    >
                      {formatInteger(d.error_count)}
                    </td>
                    <td className="px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums">
                      {formatLatency(t, d.p50_latency_ms)}
                    </td>
                    <td className="px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums">
                      {formatLatency(t, d.p95_latency_ms)}
                    </td>
                    <td className="whitespace-nowrap px-3.5 py-2 text-[12.5px] text-ink-500">
                      {d.last_inference_at ? formatDateTime(d.last_inference_at) : '-'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={page}
            total={rows.length}
            onPage={setPage}
            className="border-t border-[#f1f1f3] px-3.5 py-2 dark:border-ink-800"
          />
        </div>
      )}
          </>
        )}
      </div>
    </div>
  );
}
