/** Alerts raised by the rules: open ones first, acknowledge to mark them as seen. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BellRing, Check } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { modelMonitorApi, type MonitorAlert } from '@/api/modelMonitor';
import { Button } from '@/components/ui/Button';
import { formatDateTime, formatNumber } from '@/i18n/format';
import { metricName } from './MonitorDashboard';

export function MonitorAlerts({ deploymentId, canWrite }: { deploymentId: string; canWrite: boolean }) {
  const { t } = useTranslation('modelmonitor');
  const tt = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const qc = useQueryClient();
  const alerts = useQuery({
    queryKey: ['model-monitor', deploymentId, 'alerts'],
    queryFn: () => modelMonitorApi.alerts(deploymentId),
    refetchInterval: 30_000,
  });
  const ack = useMutation({
    mutationFn: (id: string) => modelMonitorApi.acknowledge(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['model-monitor', deploymentId, 'alerts'] });
      void qc.invalidateQueries({ queryKey: ['model-monitor', deploymentId, 'state'] });
    },
  });

  if (alerts.isPending) {
    return (
      <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
        {t('alerts.loading')}
      </p>
    );
  }
  if (alerts.isError) {
    return (
      <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
        {errorMessage(alerts.error)}
      </p>
    );
  }
  const active = alerts.data.filter((a) => a.status !== 'resolved');
  const resolved = alerts.data.filter((a) => a.status === 'resolved');
  const line = (a: MonitorAlert) =>
    t('alerts.sentence', {
      metric: metricName(tt, a.metric),
      comparator: t(`comparator.${a.comparator}`),
      threshold: formatNumber(a.threshold, { maximumSignificantDigits: 4 }),
      value: a.last_value === null ? '-' : formatNumber(a.last_value, { maximumSignificantDigits: 4 }),
    });
  return (
    <div className="space-y-3" data-testid="monitor-alerts">
      {active.length === 0 ? (
        <p role="status" className="text-[13px] text-ink-600 dark:text-ink-300">
          {t('alerts.none')}
        </p>
      ) : (
        <ul className="space-y-2">
          {active.map((a) => (
            <li
              key={a.id}
              className="flex flex-wrap items-start gap-x-3 gap-y-2 rounded-lg border border-[#ececef] px-3 py-2 dark:border-ink-800"
              data-testid="alert-row"
            >
              <BellRing className={`mt-0.5 h-4 w-4 shrink-0 ${a.status === 'open' ? 'text-danger-600 dark:text-danger-400' : 'text-ink-400'}`} aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-2 text-[13px] font-medium text-ink-900 dark:text-ink-50">
                  {a.rule_name}
                  <span className={a.status === 'open' ? 'pill-danger' : 'pill-neutral'}>{t(`alerts.status.${a.status}`)}</span>
                  {a.retrain && <span className="pill-accent">{t('alerts.retrainQueued')}</span>}
                </p>
                <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{line(a)}</p>
                <p className="text-[11.5px] text-ink-500 dark:text-ink-400">
                  {t('alerts.since', { date: formatDateTime(a.first_seen_at), count: a.occurrences })}
                </p>
              </div>
              {canWrite && a.status === 'open' && (
                <Button icon={Check} disabled={ack.isPending} onClick={() => ack.mutate(a.id)}>
                  {t('alerts.acknowledge')}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {ack.isError && (
        <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
          {errorMessage(ack.error)}
        </p>
      )}
      {resolved.length > 0 && (
        <details className="text-[12.5px]">
          <summary className="cursor-pointer text-ink-600 dark:text-ink-300">{t('alerts.resolvedCount', { count: resolved.length })}</summary>
          <ul className="mt-1.5 space-y-1">
            {resolved.map((a) => (
              <li key={a.id} className="text-ink-600 dark:text-ink-300">
                {a.rule_name} · {line(a)} · {t('alerts.resolvedAt', { date: formatDateTime(a.resolved_at) })}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
