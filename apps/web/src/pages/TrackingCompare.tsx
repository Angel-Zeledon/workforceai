/**
 * /workspaces/:wsId/projects/:projectId/tracking/compare?runs=a,b,c: runs logged
 * from code side by side: the params that differ, the final value of every
 * metric, and each metric over steps with all runs on the same chart.
 */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { trackingApi } from '@/api/endpoints';
import { SERIES_COLORS } from '@/components/tracking/chartMath';
import { StepLineChart } from '@/components/tracking/StepLineChart';
import { WithHelp } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { EMPTY_VALUE, formatDecimal } from '@/i18n/format';

export function TrackingCompare() {
  const { t } = useTranslation('runs');
  const { wsId = '', projectId = '' } = useParams<{ wsId: string; projectId: string }>();
  const [search] = useSearchParams();
  const ids = (search.get('runs') ?? '').split(',').filter(Boolean);
  const [onlyDiff, setOnlyDiff] = useState(true);
  const back = `/workspaces/${wsId}/projects/${projectId}/runs`;

  const cmp = useQuery({
    queryKey: ['tracking-compare', ids.join(',')],
    queryFn: () => trackingApi.compare(ids),
    enabled: ids.length >= 2,
  });

  if (ids.length < 2)
    return (
      <div className="space-y-4">
        <PageHeader title={t('tracking.compareTitle')} />
        <p className="text-sm text-ink-500">
          {t('tracking.comparePick')}{' '}
          <Link to={back} className="text-accent-600 hover:underline dark:text-accent-400">
            {t('tracking.allRuns')}
          </Link>
        </p>
      </div>
    );
  if (cmp.isLoading) return <p className="py-6 text-sm text-ink-500">{t('tracking.loading')}</p>;
  if (cmp.isError || !cmp.data) return <RetryErrorCard error={cmp.error} onRetry={() => void cmp.refetch()} />;

  const d = cmp.data;
  const label = (i: number) => d.runs[i]?.name || d.runs[i]!.id.slice(0, 8);
  const params = onlyDiff ? d.params.filter((p) => p.differs) : d.params;

  const legend = (
    <span className="inline-flex flex-wrap gap-x-4 gap-y-1">
      {d.runs.map((r, i) => (
        <Link key={r.id} to={`/runs/${r.id}`} className="inline-flex items-center gap-1.5 hover:underline">
          <span
            aria-hidden
            className="inline-block h-2.5 w-2.5 rounded-full"
            style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }}
          />
          {label(i)}
        </Link>
      ))}
    </span>
  );

  return (
    <div className="space-y-8">
      <PageHeader title={t('tracking.compareTitle')} meta={legend} />

      <section className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">
            <WithHelp id="runs.trackingParamsDiff">{t('tracking.params')}</WithHelp>
          </h2>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={onlyDiff} onChange={(e) => setOnlyDiff(e.target.checked)} />
            {t('tracking.onlyDifferences')}
          </label>
        </div>
        {params.length === 0 ? (
          <p className="text-sm text-ink-500">
            {d.params.length === 0 ? t('tracking.noParams') : t('tracking.sameParams')}
          </p>
        ) : (
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-sm">
              <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('tracking.param')}</th>
                  {d.runs.map((_, i) => (
                    <th key={i} className="px-4 py-2 text-left font-medium">
                      {label(i)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {params.map((p) => (
                  <tr
                    key={p.key}
                    data-differs={p.differs || undefined}
                    className="border-b border-ink-100 last:border-0 dark:border-ink-800"
                  >
                    <td className="px-4 py-2 font-mono text-xs">{p.key}</td>
                    {p.values.map((v, i) => (
                      <td
                        key={i}
                        className={`break-all px-4 py-2 font-mono text-xs ${
                          p.differs ? 'bg-accent-50/60 dark:bg-accent-500/10' : ''
                        }`}
                      >
                        {v ?? EMPTY_VALUE}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-semibold">
          <WithHelp id="runs.trackingFinalMetrics">{t('tracking.finalMetrics')}</WithHelp>
        </h2>
        {d.metrics.length === 0 ? (
          <p className="text-sm text-ink-500">{t('tracking.noMetricsTitle')}</p>
        ) : (
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-sm">
              <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('tracking.metric')}</th>
                  {d.runs.map((_, i) => (
                    <th key={i} className="px-4 py-2 text-right font-medium">
                      {label(i)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.metrics.map((m) => (
                  <tr key={m.key} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                    <td className="px-4 py-2 font-mono text-xs">{m.key}</td>
                    {m.values.map((v, i) => (
                      <td key={i} className="px-4 py-2 text-right tabular-nums">
                        {v == null ? EMPTY_VALUE : formatDecimal(v, 4)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {Object.keys(d.series).length > 0 && (
        <section className="grid gap-4 lg:grid-cols-2">
          {Object.entries(d.series).map(([key, perRun]) => (
            <div key={key} className="card">
              <StepLineChart
                title={key}
                series={perRun.map((points, i) => ({ label: label(i), points }))}
              />
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
