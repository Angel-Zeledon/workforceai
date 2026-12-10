/** One panel of a dashboard, drawn from the numbers the server read for it. */
import { useTranslation } from 'react-i18next';
import type { Panel, PanelData } from '@/api/trackingBoards';
import { PreviewPane } from '@/components/tracking/ArtifactBrowser';
import { seriesColor, type ChartSeries } from '@/components/tracking/chartMath';
import { ParallelCoordinates } from '@/components/tracking/compare/ParallelCoordinates';
import { ScatterPlot } from '@/components/tracking/compare/ScatterPlot';
import { StepLineChart } from '@/components/tracking/StepLineChart';
import { formatDecimal } from '@/i18n/format';

export function PanelView({ panel, data }: { panel: Panel; data: PanelData | undefined }) {
  const { t } = useTranslation('boards');
  if (panel.type === 'markdown')
    return (
      <p className="whitespace-pre-wrap break-words text-sm" data-i18n-ignore>
        {panel.text}
      </p>
    );
  if (!data) return <p className="text-sm text-ink-500">{t('panel.loading')}</p>;
  if (data.error) return <p className="text-sm text-danger-600 dark:text-danger-400">{t('panel.unavailable')}</p>;
  const hidden = data.hidden ? <p className="text-xs text-ink-500">{t('panel.hidden', { count: data.hidden })}</p> : null;
  const skipped = data.skipped_points ? (
    <p className="text-xs text-ink-500">{t('panel.skipped', { count: data.skipped_points })}</p>
  ) : null;
  const empty = <p className="text-sm text-ink-500">{t('panel.empty')}</p>;
  switch (panel.type) {
    case 'line': {
      const series: ChartSeries[] = (data.series ?? []).map((s) => ({
        label: `${s.run} · ${s.metric}`,
        points: s.points.map(([step, value]) => ({ step, value })),
      }));
      if (series.length === 0) return empty;
      return (
        <>
          <StepLineChart
            title={panel.title || panel.metrics.join(', ')}
            series={series}
            smoothing={panel.smoothing}
            logY={panel.log_y}
            xMode={panel.x === 'time' ? 'relative' : 'step'}
          />
          {skipped}
          {hidden}
        </>
      );
    }
    case 'scatter': {
      const pts = (data.points ?? []).map((p, i) => ({ id: p.id, label: p.name, color: seriesColor(i), x: p.x, y: p.y }));
      if (pts.length === 0) return empty;
      return (
        <>
          <ScatterPlot title={panel.title} xLabel={panel.x} yLabel={panel.y} points={pts} />
          {hidden}
        </>
      );
    }
    case 'bar': {
      const bars = data.bars ?? [];
      if (bars.length === 0) return empty;
      const max = Math.max(...bars.map((b) => Math.abs(b.value)), 1e-12);
      return (
        <div className="space-y-1.5" role="list" aria-label={panel.title || panel.metric}>
          {bars.map((b, i) => (
            <div key={b.id} role="listitem" className="flex items-center gap-2 text-xs">
              <span className="w-28 shrink-0 truncate" title={b.name}>
                {b.name}
              </span>
              <span className="h-3 rounded" style={{ width: `${(Math.abs(b.value) / max) * 100}%`, background: seriesColor(i), minWidth: 2 }} />
              <span className="tabular-nums">{formatDecimal(b.value, 4)}</span>
            </div>
          ))}
          {hidden}
        </div>
      );
    }
    case 'table': {
      const rows = data.rows ?? [];
      if (rows.length === 0) return empty;
      return (
        <div className="max-h-80 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
          <table className="w-full text-xs">
            <thead className="bg-ink-50 dark:bg-ink-900">
              <tr>
                <th className="px-3 py-1.5 text-left font-medium">{t('panel.run')}</th>
                {(data.columns ?? []).map((c) => (
                  <th key={c} className="whitespace-nowrap px-3 py-1.5 text-left font-medium">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="border-t border-ink-100 dark:border-ink-800">
                  <td className="px-3 py-1">{r.name}</td>
                  {r.values.map((v, i) => (
                    <td key={i} className="whitespace-nowrap px-3 py-1 font-mono">
                      {typeof v === 'number' ? formatDecimal(v, 4) : (v ?? '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {hidden}
        </div>
      );
    }
    case 'parallel': {
      const rows = data.rows ?? [];
      const cols = data.columns ?? [];
      if (rows.length === 0 || cols.length < 2) return empty;
      return (
        <>
          <ParallelCoordinates
            title={panel.title}
            runs={rows.map((r, i) => ({ id: r.id, label: r.name, color: seriesColor(i) }))}
            axes={cols.map((c, i) => ({ id: c, label: c, values: rows.map((r) => (r.values[i] ?? null) as number | null) }))}
          />
          {hidden}
        </>
      );
    }
    case 'media': {
      const items = data.items ?? [];
      if (items.length === 0) return empty;
      return (
        <div className="space-y-3">
          {items.map((it) => (
            <div key={it.id} className="space-y-1">
              <p className="text-xs font-medium">{it.name}</p>
              {it.size === null ? (
                <p className="text-xs text-ink-500">{t('panel.noFile', { path: it.path })}</p>
              ) : (
                <PreviewPane runId={it.id} path={it.path} onDownload={() => undefined} />
              )}
            </div>
          ))}
          {hidden}
        </div>
      );
    }
    default:
      return empty;
  }
}
