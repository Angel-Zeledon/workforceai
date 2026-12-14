/** One small chart per monitoring family, plus what drifted most in the latest window. */
import { useTranslation } from 'react-i18next';
import type { Granularity, MonitorWindow, SegmentLevel } from '@/api/modelMonitor';
import { formatNumber, formatPercent } from '@/i18n/format';
import { MiniLineChart } from './MiniLineChart';
import {
  DASHBOARD_FAMILIES,
  familySeries,
  isUnitRange,
  splitByScale,
  windowLabel,
  type DashboardFamily,
} from './modelMonitor.helpers';

/** A translation lookup for keys built at run time (metric names come from the server). */
function useLoose() {
  const { t } = useTranslation('modelmonitor');
  return t as unknown as (key: string, options?: Record<string, unknown>) => string;
}

// eslint-disable-next-line react-refresh/only-export-components
export function metricName(t: (key: string, options?: Record<string, unknown>) => string, metric: string): string {
  if (metric.startsWith('custom:')) return metric.slice('custom:'.length);
  return t(`metrics.${metric}`, { defaultValue: metric });
}

export function MonitorDashboard({
  windows,
  granularity,
  task,
  customNames,
}: {
  windows: MonitorWindow[];
  granularity: Granularity;
  task: string | null;
  customNames: string[];
}) {
  const { t } = useTranslation('modelmonitor');
  const tt = useLoose();
  if (windows.length === 0) {
    return (
      <p role="status" className="text-[13px] text-ink-600 dark:text-ink-300" data-testid="dashboard-empty">
        {t('dashboard.empty')}
      </p>
    );
  }
  const labels = windows.map((w) => windowLabel(w, granularity));
  const provisional = windows.map((w) => w.perf_status === 'provisional');
  const latest = [...windows].reverse().find((w) => w.n_rows > 0) ?? windows[windows.length - 1]!;
  const anyProvisional = provisional.some(Boolean);

  return (
    <div className="space-y-4" data-testid="monitor-dashboard">
      <p className="text-[12px] text-ink-500 dark:text-ink-400">
        {t('dashboard.latest', { start: windowLabel(latest, granularity), rows: formatNumber(latest.n_rows) })}
      </p>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {DASHBOARD_FAMILIES.map((family) => {
          const keys = familySeries(family, task, windows, customNames);
          if (keys.length === 0) return null;
          return (
            <section
              key={family}
              aria-label={t(`families.${family}`)}
              className="rounded-lg border border-[#ececef] p-3 dark:border-ink-800"
              data-testid={`family-${family}`}
            >
              <h4 className="mb-1.5 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t(`families.${family}`)}</h4>
              <div className="space-y-3">
                {splitByScale(keys).map((group) => (
                  <MiniLineChart
                    key={group.join(',')}
                    title={t(`families.${family}`)}
                    labels={labels}
                    provisional={family === 'performance' || family === 'custom' ? provisional : undefined}
                    fixedRange={group.every(isUnitRange) ? [0, 1] : undefined}
                    percent={group.every(isUnitRange)}
                    series={group.map((k) => ({
                      key: k,
                      label: metricName(tt, k),
                      values: windows.map((w) => w.metrics[k]),
                    }))}
                  />
                ))}
              </div>
              {family === 'performance' && anyProvisional && (
                <p className="mt-2 text-[11.5px] text-ink-500 dark:text-ink-400" data-testid="provisional-note">
                  {t('dashboard.provisional')}
                </p>
              )}
            </section>
          );
        })}
      </div>
      <LatestDetails window={latest} task={task} />
    </div>
  );
}

function LatestDetails({ window: w, task }: { window: MonitorWindow; task: string | null }) {
  const { t } = useTranslation('modelmonitor');
  const d = w.details;
  if (!d) return null;
  const drift = (d.top_drift ?? []).map((f) => ({ feature: f, psi: d.features?.[f]?.psi }));
  const segs = Object.entries(d.segments ?? {});
  const attr = d.attribution;
  const perf = d.performance;
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {drift.length > 0 && (
        <section className="rounded-lg border border-[#ececef] p-3 dark:border-ink-800" data-testid="top-drift">
          <h4 className="mb-1.5 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t('dashboard.topDrift')}</h4>
          <ol className="space-y-1">
            {drift.map((r) => (
              <li key={r.feature} className="flex items-baseline justify-between gap-2 text-[12.5px]">
                <span className="min-w-0 truncate text-ink-800 dark:text-ink-100">{r.feature}</span>
                <span className="font-mono tabular-nums text-ink-600 dark:text-ink-300">
                  {typeof r.psi === 'number' ? formatNumber(r.psi, { maximumSignificantDigits: 3 }) : '-'}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}
      {perf && (
        <section className="rounded-lg border border-[#ececef] p-3 dark:border-ink-800" data-testid="perf-status">
          <h4 className="mb-1.5 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t('dashboard.performanceStatus')}</h4>
          <p className="text-[12.5px] text-ink-700 dark:text-ink-200">
            {t(`perfStatus.${perf.status}`)} · {t('dashboard.labelled', { count: perf.n_labelled })}
          </p>
        </section>
      )}
      {attr && (
        <section className="rounded-lg border border-[#ececef] p-3 dark:border-ink-800" data-testid="attribution">
          <h4 className="mb-1.5 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t('dashboard.attribution')}</h4>
          <ul className="space-y-1.5">
            {Object.entries(attr.current)
              .slice(0, 8)
              .map(([f, v]) => (
                <li key={f} className="text-[12.5px]">
                  <div className="flex justify-between gap-2">
                    <span className="min-w-0 truncate text-ink-800 dark:text-ink-100">{f}</span>
                    <span className="font-mono tabular-nums text-ink-600 dark:text-ink-300">
                      {formatPercent(v, 0)} / {formatPercent(attr.baseline[f] ?? 0, 0)}
                    </span>
                  </div>
                  <span className="mt-0.5 block h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
                    <span className="block h-full rounded-full bg-accent-600" style={{ width: `${Math.round(Math.min(1, v) * 100)}%` }} />
                  </span>
                </li>
              ))}
          </ul>
          <p className="mt-1.5 text-[11.5px] text-ink-500 dark:text-ink-400">{t('dashboard.attributionLegend')}</p>
        </section>
      )}
      {segs.length > 0 && (
        <section className="rounded-lg border border-[#ececef] p-3 md:col-span-2 dark:border-ink-800" data-testid="segments">
          <h4 className="mb-1.5 text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t('dashboard.segments')}</h4>
          <div className="space-y-3">
            {segs.map(([col, levels]) => (
              <SegmentTable key={col} column={col} levels={levels} task={task} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function SegmentTable({ column, levels, task }: { column: string; levels: SegmentLevel[]; task: string | null }) {
  const { t } = useTranslation('modelmonitor');
  const tt = useLoose();
  const showMetric = levels.some((l) => typeof l.value === 'number');
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[26rem] text-left text-[12.5px]">
        <caption className="mb-1 text-left text-[12px] font-medium text-ink-600 dark:text-ink-300">{column}</caption>
        <thead className="text-ink-500 dark:text-ink-400">
          <tr>
            <th className="py-1 pr-3 font-medium">{t('dashboard.segLevel')}</th>
            <th className="py-1 pr-3 text-right font-medium">{t('dashboard.segRows')}</th>
            <th className="py-1 pr-3 text-right font-medium">{task === 'regression' ? t('metrics.prediction_mean') : t('metrics.positive_rate')}</th>
            {showMetric && <th className="py-1 text-right font-medium">{t('dashboard.segMetric')}</th>}
          </tr>
        </thead>
        <tbody>
          {levels.map((l) => (
            <tr key={l.level} className="border-t border-[#f1f1f3] dark:border-ink-800">
              <td className="py-1 pr-3 text-ink-800 dark:text-ink-100">{l.level}</td>
              <td className="py-1 pr-3 text-right font-mono tabular-nums">{formatNumber(l.n)}</td>
              <td className="py-1 pr-3 text-right font-mono tabular-nums">
                {typeof l.positive_rate === 'number'
                  ? formatPercent(l.positive_rate, 1)
                  : typeof l.prediction_mean === 'number'
                    ? formatNumber(l.prediction_mean, { maximumSignificantDigits: 4 })
                    : '-'}
              </td>
              {showMetric && (
                <td className="py-1 text-right font-mono tabular-nums">
                  {typeof l.value === 'number' ? `${metricName(tt, l.metric ?? '')} ${formatNumber(l.value, { maximumSignificantDigits: 3 })}` : '-'}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export type { DashboardFamily };
