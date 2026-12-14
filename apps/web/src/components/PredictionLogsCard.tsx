/**
 * Recent prediction-logs panel for a deployment.
 *
 * Backend: GET /api/v1/deployments/{id}/prediction-logs
 *   query params: limit, offset, status_filter ('ok' | 'error')
 *
 * Pagination is single-page (limit=25) to keep the panel compact;
 * power users can hit the API directly for deeper history.
 */

import { WithHelp } from '@/components/ui/HelpTip';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { deploymentsApi } from '@/api/endpoints';
import { formatDateTime, formatFixed } from '@/i18n/format';
import { StatusChip } from '@/components/deploy/StatusChip';

export interface PredictionLogsCardProps {
  deploymentId: string;
}

const PAGE_SIZE = 25;

export function PredictionLogsCard({ deploymentId }: PredictionLogsCardProps) {
  const { t } = useTranslation('deploy');
  const [statusFilter, setStatusFilter] = useState<'all' | 'ok' | 'error'>('all');

  const { data, isPending, error, refetch, isFetching } = useQuery({
    queryKey: ['deployments', deploymentId, 'logs', statusFilter],
    queryFn: () =>
      deploymentsApi.predictionLogs(deploymentId, {
        limit: PAGE_SIZE,
        offset: 0,
        status_filter: statusFilter === 'all' ? undefined : statusFilter,
      }),
    refetchInterval: 5000,
  });

  return (
    <section>
      <div className="flex items-center justify-between mb-3">
        <h2 className="h-section">{t('logs.title')}</h2>
        <div className="flex items-center gap-2">
          <select
            aria-label={t('logs.statusFilterAria')}
            className="input py-1 text-xs w-auto"
            value={statusFilter}
            onChange={(e) =>
              setStatusFilter(e.target.value as 'all' | 'ok' | 'error')
            }
          >
            <option value="all">{t('logs.filterAll')}</option>
            <option value="ok">{t('logs.filterOk')}</option>
            <option value="error">{t('logs.filterError')}</option>
          </select>
          <button
            className="btn-secondary text-xs py-1.5 px-2.5"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            {isFetching ? '…' : t('actions.refresh', { ns: 'common' })}
          </button>
        </div>
      </div>

      {isPending ? (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      ) : error ? (
        <div className="card text-sm text-danger-700 dark:text-danger-400">
          {t('logs.loadError')}
        </div>
      ) : !data || data.items.length === 0 ? (
        <p className="text-sm text-ink-500">{t('logs.empty')}</p>
      ) : (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('logs.colWhen')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('fields.status', { ns: 'common' })}</th>
                  <th className="px-4 py-2 text-right font-medium">{t('logs.colRows')}</th>
                  <th className="px-4 py-2 text-right font-medium">{t('logs.colLatency')}</th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.requestId">{t('logs.colRequestId')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.traceAudit">{t('logs.colTrace')}</WithHelp></th>
                  <th className="px-4 py-2 text-left font-medium">{t('logs.colError')}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((log) => (
                  <tr
                    key={log.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                  >
                    <td className="px-4 py-2 text-xs text-ink-700 dark:text-ink-300 whitespace-nowrap">
                      {formatDateTime(log.created_at)}
                    </td>
                    <td className="px-4 py-2">
                      {log.status === 'ok' ? (
                        <StatusChip tone="success">{t('logs.ok')}</StatusChip>
                      ) : (
                        <StatusChip tone="danger">{t('logs.error')}</StatusChip>
                      )}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums text-ink-700 dark:text-ink-300">
                      {log.n_rows}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums text-ink-700 dark:text-ink-300">
                      {log.latency_ms != null
                        ? t('logs.latency', { value: formatFixed(log.latency_ms, 1) })
                        : '—'}
                    </td>
                    <td
                      className="px-4 py-2 font-mono text-xs text-ink-500 max-w-[12rem] truncate"
                      title={log.request_id}
                    >
                      {log.request_id.slice(0, 8)}…
                    </td>
                    <td className="px-4 py-2 text-xs text-ink-600 dark:text-ink-300">
                      {log.trace_id ? (
                        <details>
                          <summary className="cursor-pointer font-mono" title={log.trace_id}>
                            {log.trace_id.slice(0, 8)}…
                          </summary>
                          <dl className="mt-1 space-y-0.5">
                            <dt className="text-ink-500">{t('logs.traceId')}</dt>
                            <dd className="break-all font-mono text-[11px]" data-i18n-ignore>{log.trace_id}</dd>
                            <dt className="text-ink-500">{t('logs.modelVersion')}</dt>
                            <dd className="break-all font-mono text-[11px]" data-i18n-ignore>{log.model_version_id ?? '—'}</dd>
                            <dt className="text-ink-500">{t('logs.inputHash')}</dt>
                            <dd className="break-all font-mono text-[11px]" data-i18n-ignore>{log.input_hash ?? '—'}</dd>
                          </dl>
                        </details>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="px-4 py-2 text-xs text-danger-700 dark:text-danger-400 max-w-[20rem]">
                      {log.error ? (
                        <details>
                          <summary className="cursor-pointer">{t('logs.errorSummary')}</summary>
                          <code className="mt-1 block whitespace-pre-wrap break-words font-mono text-[11px]">
                            {log.error}
                          </code>
                        </details>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <p className="text-xs text-ink-500 mt-2">
        {t('logs.footer', { n: PAGE_SIZE })}
      </p>
    </section>
  );
}
