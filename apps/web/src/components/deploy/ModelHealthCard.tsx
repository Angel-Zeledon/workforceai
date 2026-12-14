/** Daily model health of a deployment: headline numbers and one row per day (also published as a data source). */
import { useState } from 'react';
import { Activity } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { predSinkApi } from '@/api/endpoints';
import { formatMeasure } from '@/components/deploy/predSink.helpers';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { intlLocale } from '@/i18n/format';

const DAYS = [7, 30, 90];
const KPI_SHOWN = ['volume', 'error_rate', 'latency_p95', 'drift_status', 'cost', 'outcomes'] as const;

export function ModelHealthCard({ deploymentId }: { deploymentId: string }) {
  const { t } = useTranslation('predsink');
  const [days, setDays] = useState(30);
  const q = useQuery({
    queryKey: ['deployment-health', deploymentId, days],
    queryFn: () => predSinkApi.health(deploymentId, days),
    retry: false,
  });
  const lang = intlLocale();
  const rows = (q.data?.rows ?? []).filter((r) => r.requests > 0 || r.drift_score !== null || r.outcomes > 0);
  return (
    <Card
      header={
        <>
          <Activity className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="deploy.predHealth">{t('health.title')}</WithHelp>
          <span className="ml-auto">
            <select
              aria-label={t('health.days')}
              className="rounded-lg border border-ink-200 bg-white px-2 py-1 text-[12.5px] dark:border-ink-700 dark:bg-ink-900"
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
            >
              {DAYS.map((d) => (
                <option key={d} value={d}>
                  {t('health.lastDays', { days: d })}
                </option>
              ))}
            </select>
          </span>
        </>
      }
    >
      {q.isError ? (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(q.error)}
        </p>
      ) : !q.data ? (
        <p className="text-[13px] text-ink-500">{t('loading')}</p>
      ) : (
        <div className="space-y-3">
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6" data-testid="health-kpis">
            {KPI_SHOWN.map((m) => (
              <div key={m} className="rounded-lg border border-ink-100 px-2.5 py-2 dark:border-ink-800">
                <dt className="text-[11.5px] text-ink-500">{t(`measure.${m}`)}</dt>
                <dd className="text-[15px] font-semibold text-ink-900 dark:text-ink-50">
                  {formatMeasure(m, q.data.kpis[m], lang)}
                </dd>
              </div>
            ))}
          </dl>
          {rows.length === 0 ? (
            <p className="text-[13px] text-ink-500">{t('health.empty')}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[12.5px]">
                <thead className="text-ink-500">
                  <tr>
                    <th className="py-1 pr-3 font-medium">{t('health.col.date')}</th>
                    {(['volume', 'requests', 'errors', 'latency_p95', 'drift_score', 'cost', 'outcomes'] as const).map((m) => (
                      <th key={m} className="py-1 pr-3 font-medium">
                        {t(`measure.${m}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[...rows].reverse().map((r) => (
                    <tr key={r.date} className="border-t border-ink-100 dark:border-ink-800">
                      <td className="py-1 pr-3 tabular-nums">{r.date}</td>
                      <td className="py-1 pr-3 tabular-nums">{formatMeasure('volume', r.rows_scored, lang)}</td>
                      <td className="py-1 pr-3 tabular-nums">{formatMeasure('requests', r.requests, lang)}</td>
                      <td className="py-1 pr-3 tabular-nums">{formatMeasure('errors', r.errors, lang)}</td>
                      <td className="py-1 pr-3 tabular-nums">{formatMeasure('latency_p95', r.latency_p95_ms, lang)}</td>
                      <td className="py-1 pr-3 tabular-nums">
                        {formatMeasure('drift_score', r.drift_score, lang)}
                        {r.drift_status && r.drift_status !== 'none' ? ` (${r.drift_status})` : ''}
                      </td>
                      <td className="py-1 pr-3 tabular-nums">{formatMeasure('cost', r.cost, lang)}</td>
                      <td className="py-1 pr-3 tabular-nums">{formatMeasure('outcomes', r.outcomes, lang)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-[12px] text-ink-500">{t('health.published')}</p>
        </div>
      )}
    </Card>
  );
}
