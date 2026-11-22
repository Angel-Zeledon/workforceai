/**
 * /workspaces/:wsId/deployments — workspace-level deployments list.
 *
 * Tabs: Endpoints (the list) and Health (alert rules, metrics and drift,
 * formerly the /monitoring and /drift pages).
 *
 * Shows every active / paused / archived deployment in the workspace, with
 * at-a-glance p50 / p95 latency, inference count, and error count.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';
import { useUrlTab } from '@/nav/useUrlTab';
import { Tabs } from '@/components/ui/Tabs';
import { DriftBody } from '@/components/monitoring/DriftBody';
import { MonitoringBody } from '@/components/monitoring/MonitoringBody';
import { deploymentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { ChevronRight, Rocket } from 'lucide-react';
import { authLabel, formatLatency, statusLabel, statusTone } from '@/components/deploy/deploymentStatus';
import { StatusChip } from '@/components/deploy/StatusChip';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime, formatInteger } from '@/i18n/format';

const TH = 'px-3.5 py-2 text-left text-[11.5px] font-medium';

export function Deployments() {
  const { t } = useTranslation('deploy');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [rawPage, setPage] = useState(0);

  const tab = useUrlTab({
    tabs: [
      { value: 'endpoints', label: t('deployments.tabs.endpoints') },
      { value: 'health', label: t('deployments.tabs.health') },
    ],
    'aria-label': t('deployments.tabs.label'),
  });

  const deployments = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
    // Latency metrics update on every /predict; a 5 s poll keeps them alive-ish.
    refetchInterval: 5000,
  });
  const page = clampPage(rawPage, deployments.data?.length ?? 0);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t('deployments.title')}
        meta={<span>{t('deployments.subtitle')}</span>}
        primary={{ label: t('deployments.deployModel'), icon: Rocket, to: `/workspaces/${wsId}/models` }}
        tabs={<Tabs {...tab.tabsProps} />}
      />

      <div {...tab.panelProps}>
        {tab.value === 'health' ? (
          <div className="space-y-8">
            <MonitoringBody wsId={wsId} />
            <DriftBody wsId={wsId} />
          </div>
        ) : (
          <>

      {deployments.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {deployments.error && <p className="error">{errorMessage(deployments.error)}</p>}

      {deployments.data && deployments.data.length === 0 && (
        <EmptyState
          icon={Rocket}
          title={t('deployments.emptyTitle')}
          description={t('deployments.emptyBody')}
          nextStep={{ label: t('deployments.emptyNextStep'), to: `/workspaces/${wsId}/monitoring` }}
          action={{ label: t('deployments.emptyAction'), to: `/workspaces/${wsId}/models` }}
        />
      )}

      {deployments.data && deployments.data.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
          {/* Phones: one compact row per deployment. */}
          <ul className="divide-y divide-[#f1f1f3] sm:hidden dark:divide-ink-800" aria-label={t('deployments.listAria')}>
            {paginate(deployments.data, page).map((d) => (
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
                  <th className={TH}>{t('deployments.colEndpoint')}</th>
                  <th className={TH}>{t('fields.status', { ns: 'common' })}</th>
                  <th className={TH}>{t('deployments.colAccess')}</th>
                  <th className={`${TH} text-right`}>{t('deployments.colPredictions')}</th>
                  <th className={`${TH} text-right`}>{t('deployments.colErrors')}</th>
                  <th className={`${TH} text-right`}>{t('deployments.colP50')}</th>
                  <th className={`${TH} text-right`}>{t('deployments.colP95')}</th>
                  <th className={TH}>{t('deployments.colLastPrediction')}</th>
                </tr>
              </thead>
              <tbody className="text-ink-800 dark:text-ink-100">
                {paginate(deployments.data, page).map((d) => (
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
            total={deployments.data.length}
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
