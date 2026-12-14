/**
 * Platform admin > Queues tab (`/admin/users?tab=queues`) — Phase 14 queue + worker visibility.
 *
 * Two cards side-by-side: per-queue depth (queued / running / 1h
 * throughput) and active workers (id, in-flight jobs, last lock).
 * Polls every 5s while open so the dashboard reads "live" without
 * the user needing to refresh.
 */

import { WithHelp } from '@/components/ui/HelpTip';
import { useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { queueAdminApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { EMPTY_VALUE, formatInteger, formatRelativeTime } from '@/i18n/format';

function ageLabel(iso: string | null): string {
  if (!iso) return EMPTY_VALUE;
  // Clamp future timestamps (clock skew) to "now", as the old label did.
  const ts = Math.min(Date.now(), new Date(iso).getTime());
  return formatRelativeTime(ts);
}

export function QueuePanel() {
  const { t } = useTranslation('admin');
  const queues = useQuery({
    queryKey: ['admin', 'queues'],
    queryFn: queueAdminApi.queues,
    refetchInterval: 5000,
  });
  const workers = useQuery({
    queryKey: ['admin', 'workers'],
    queryFn: queueAdminApi.workers,
    refetchInterval: 5000,
  });
  const system = useQuery({
    queryKey: ['admin', 'system'],
    queryFn: queueAdminApi.system,
    refetchInterval: 15000,
  });

  return (
    <div className="space-y-6">
      <p className="hint">{t('queueAdmin.subtitle')}</p>

      <section>
        <h2 className="h-section mb-3"><WithHelp id="platform.systemCapabilities">{t('queueAdmin.systemTitle')}</WithHelp></h2>
        {system.isLoading && (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        )}
        {system.error && (
          <div role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
            <p className="font-medium">{t('queueAdmin.systemLoadError')}</p>
            <p className="mt-1 text-xs">{errorMessage(system.error)}</p>
          </div>
        )}
        {system.data && (
          <div className="card grid gap-3 md:grid-cols-3 text-sm">
            <div>
              <div className="muted small"><WithHelp id="platform.runsBackend">{t('queueAdmin.runsBackend')}</WithHelp></div>
              <div className="font-mono mt-0.5">{system.data.runs_backend}</div>
              {system.data.runs_backend === 'redis' && (
                <div className="mt-1 text-xs">
                  <WithHelp id="platform.redis">{t('queueAdmin.redis')}</WithHelp>{' '}
                  {system.data.redis.healthy ? (
                    <span className="pill-success">{t('queueAdmin.healthy')}</span>
                  ) : (
                    <span className="pill-danger">{t('queueAdmin.unreachable')}</span>
                  )}
                  {system.data.redis.error && (
                    <span className="ml-2 text-danger-700 dark:text-danger-400">
                      {t('queueAdmin.errorDetail', { detail: system.data.redis.error })}
                    </span>
                  )}
                </div>
              )}
            </div>
            <div>
              <div className="muted small"><WithHelp id="platform.gpu">{t('queueAdmin.gpu')}</WithHelp></div>
              {system.data.gpu.available ? (
                <>
                  <div className="font-mono mt-0.5">
                    {t('queueAdmin.gpuDevices', { count: system.data.gpu.count })}
                  </div>
                  <div className="text-xs mt-1 text-ink-500 truncate">
                    {system.data.gpu.devices.join(', ')}
                  </div>
                  <div className="text-xs mt-1 muted">
                    <Trans
                      t={t}
                      i18nKey="queueAdmin.gpuDetectedVia"
                      values={{ source: system.data.gpu.source }}
                      components={{ code: <code className="font-mono" /> }}
                    />
                  </div>
                </>
              ) : (
                <>
                  <div className="font-mono mt-0.5 text-ink-500">
                    {t('queueAdmin.gpuNone')}
                  </div>
                  {system.data.gpu.error && (
                    <div className="text-xs mt-1 text-ink-500">
                      {t('queueAdmin.errorDetail', { detail: system.data.gpu.error })}
                    </div>
                  )}
                </>
              )}
            </div>
            <div>
              <div className="muted small"><WithHelp id="platform.workerQueues">{t('queueAdmin.workerQueues')}</WithHelp></div>
              <div className="flex flex-wrap gap-1 mt-0.5">
                {system.data.worker_queues.map((q) => (
                  <span
                    key={q}
                    className={
                      q === 'gpu' && !system.data?.gpu.available
                        ? 'pill-warn'
                        : 'pill-neutral'
                    }
                    title={
                      q === 'gpu' && !system.data?.gpu.available
                        ? t('queueAdmin.gpuQueueWarning')
                        : undefined
                    }
                  >
                    {q}
                  </span>
                ))}
              </div>
            </div>
          </div>
        )}
      </section>

      <section>
        <h2 className="h-section mb-3"><WithHelp id="platform.queue">{t('queueAdmin.queuesTitle')}</WithHelp></h2>
        {queues.isLoading && (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        )}
        {queues.error && (
          <div role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
            <p className="font-medium">{t('queueAdmin.queuesLoadError')}</p>
            <p className="mt-1 text-xs">{errorMessage(queues.error)}</p>
          </div>
        )}
        {queues.data && queues.data.queues.length === 0 && (
          <div className="card text-sm text-ink-500">
            {t('queueAdmin.queuesEmpty')}
          </div>
        )}
        {queues.data && queues.data.queues.length > 0 && (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto table-scroll">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('queueAdmin.colQueue')}</th>
                  <th className="px-4 py-2 text-right font-medium"><WithHelp id="platform.queued">{t('queueAdmin.colQueued')}</WithHelp></th>
                  <th className="px-4 py-2 text-right font-medium">{t('queueAdmin.colRunning')}</th>
                  <th className="px-4 py-2 text-right font-medium"><WithHelp id="platform.failedJobs">{t('queueAdmin.colFailed')}</WithHelp></th>
                  <th className="px-4 py-2 text-right font-medium">
                    {t('queueAdmin.colSucceeded')}
                  </th>
                  <th className="px-4 py-2 text-right font-medium">
                    <WithHelp id="platform.throughput">{t('queueAdmin.colThroughput')}</WithHelp>
                  </th>
                </tr>
              </thead>
              <tbody>
                {queues.data.queues.map((q) => (
                  <tr
                    key={q.name}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    <td className="px-4 py-2 font-medium">{q.name}</td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {q.queued > 0 ? (
                        <span className="pill-accent">{formatInteger(q.queued)}</span>
                      ) : (
                        formatInteger(q.queued)
                      )}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {formatInteger(q.running)}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {q.failed > 0 ? (
                        <span className="text-danger-700 dark:text-danger-400">{formatInteger(q.failed)}</span>
                      ) : (
                        formatInteger(q.failed)
                      )}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {formatInteger(q.succeeded)}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {formatInteger(q.recent_throughput_1h)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
      </section>

      <section>
        <h2 className="h-section mb-3"><WithHelp id="platform.workerLock">{t('queueAdmin.workersTitle')}</WithHelp></h2>
        {workers.isLoading && (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        )}
        {workers.error && (
          <div role="alert" className="card text-sm text-danger-700 dark:text-danger-400">
            <p className="font-medium">{t('queueAdmin.workersLoadError')}</p>
            <p className="mt-1 text-xs">{errorMessage(workers.error)}</p>
          </div>
        )}
        {workers.data && workers.data.workers.length === 0 && (
          <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center">
            <p className="text-sm font-semibold text-ink-900 dark:text-ink-50">
              {t('queueAdmin.workersEmptyTitle')}
            </p>
            <p className="mt-1 text-xs text-ink-500">
              <Trans t={t} i18nKey="queueAdmin.workersEmptyBody" components={{ code: <code /> }} />
            </p>
          </div>
        )}
        {workers.data && workers.data.workers.length > 0 && (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto table-scroll">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('queueAdmin.colWorker')}</th>
                  <th className="px-4 py-2 text-right font-medium">
                    <WithHelp id="platform.inFlight">{t('queueAdmin.colInFlight')}</WithHelp>
                  </th>
                  <th className="px-4 py-2 text-left font-medium">
                    {t('queueAdmin.colLastLock')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {workers.data.workers.map((w) => (
                  <tr
                    key={w.worker_id}
                    className="border-t border-ink-200 dark:border-ink-800"
                  >
                    <td className="px-4 py-2 font-mono text-xs">
                      {w.worker_id}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {formatInteger(w.running_jobs)}
                    </td>
                    <td className="px-4 py-2 text-xs text-ink-500">
                      {ageLabel(w.last_lock_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
