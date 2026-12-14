/**
 * Hand-written SVG charts (bar, line, stacked bar, area, funnel) for Explore and the semantic-model
 * preview. No chart library: scales and paths come from `pivotChart.ts`.
 */
import { useTranslation } from 'react-i18next';
import { formatCompact, formatNumber, formatPercent } from '@/i18n/format';
import {
  areaPath,
  clipPoints,
  funnelSteps,
  labelIndices,
  lineSegments,
  niceScale,
  seriesColor,
  stackLayout,
  valueRange,
  type ChartData,
  type ChartType,
} from './pivotChart';

const W = 640;
const H = 300;
const M = { l: 58, r: 12, t: 12, b: 52 };
const AXIS_TEXT = 'fill-ink-500 dark:fill-ink-400';
const GRID = 'stroke-ink-200 dark:stroke-ink-700';

const short = (s: string, n = 14): string => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export interface PivotChartProps {
  data: ChartData;
  type: ChartType | 'funnel';
  /** Short name used in the accessible summary. */
  title?: string;
}

export function PivotChart({ data, type, title }: PivotChartProps) {
  const { t } = useTranslation('explore');
  if (!data.x.length || !data.series.length) {
    return <p className="text-sm text-ink-500 dark:text-ink-400">{t('chart.empty')}</p>;
  }
  if (type === 'funnel') return <Funnel data={data} title={title} />;
  return <Plot data={data} type={type} title={title} />;
}

function valueFormatter(data: ChartData) {
  return (v: number): string => (data.percent ? formatPercent(v, 0) : formatCompact(v));
}

function Legend({ data }: { data: ChartData }) {
  const { t } = useTranslation('explore');
  if (data.series.length < 2) return null;
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[12px]" aria-label={t('chart.legend')}>
      {data.series.map((s, i) => (
        <li key={`${s.name}-${i}`} className="inline-flex items-center gap-1.5">
          <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: seriesColor(i) }} />
          {s.name}
        </li>
      ))}
    </ul>
  );
}

function Plot({ data: full, type, title }: { data: ChartData; type: ChartType; title?: string }) {
  const { t } = useTranslation('explore');
  const { data, clipped } = clipPoints(full, type);
  const n = data.x.length;
  const stacked = type === 'stacked_bar';
  const fmt = valueFormatter(data);
  const { lo, hi } = valueRange(data.series, n, stacked);
  const scale = niceScale(lo, hi);
  const pw = W - M.l - M.r;
  const ph = H - M.t - M.b;
  const band = pw / n;
  const xAt = (i: number) => M.l + band * (i + 0.5);
  const yAt = (v: number) => M.t + ph - ((v - scale.min) / (scale.max - scale.min)) * ph;
  const zero = yAt(0);
  const labels = labelIndices(n);
  const longest = Math.max(...data.x.map((x) => x.length));
  const rotate = longest > 6;
  const stack = stacked ? stackLayout(data.series, n) : [];
  const groupW = band * 0.8;
  const barW = stacked ? groupW : groupW / data.series.length;
  const typeName = t(`chart.types.${type}`);
  const summary = t('chart.summary', {
    title: title ?? typeName,
    type: typeName,
    points: n,
    series: data.series.map((s) => s.name).join(', '),
    min: fmt(lo),
    max: fmt(hi),
  });
  const cut = full.truncatedSeries || clipped > 0;
  return (
    <figure className="space-y-2" role="img" aria-label={summary} data-testid="pivot-chart">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" aria-hidden="true">
        {scale.ticks.map((tk) => (
          <g key={tk}>
            <line x1={M.l} x2={W - M.r} y1={yAt(tk)} y2={yAt(tk)} className={GRID} strokeWidth={tk === 0 ? 1.5 : 0.75} />
            <text x={M.l - 6} y={yAt(tk) + 4} textAnchor="end" fontSize="11" className={AXIS_TEXT}>
              {fmt(tk)}
            </text>
          </g>
        ))}
        {data.x.map((x, i) =>
          labels.has(i) ? (
            <text
              key={i}
              x={xAt(i)}
              y={H - M.b + 16}
              fontSize="11"
              textAnchor={rotate ? 'end' : 'middle'}
              transform={rotate ? `rotate(-30 ${xAt(i)} ${H - M.b + 16})` : undefined}
              className={AXIS_TEXT}
            >
              {short(x)}
              <title>{x}</title>
            </text>
          ) : null,
        )}
        {(type === 'bar' || stacked) &&
          data.series.map((s, k) =>
            s.values.map((v, i) => {
              if (v === null || !Number.isFinite(v)) return null;
              const a = stacked ? stack[k]![i]! : { y0: 0, y1: v };
              const x = stacked ? xAt(i) - groupW / 2 : xAt(i) - groupW / 2 + k * barW;
              const top = Math.min(yAt(a.y0), yAt(a.y1));
              const h = Math.max(Math.abs(yAt(a.y1) - yAt(a.y0)), 0.5);
              return (
                <rect key={`${k}-${i}`} x={x + 0.5} y={top} width={Math.max(barW - 1, 1)} height={h} rx="1.5" fill={seriesColor(k)}>
                  <title>{`${data.x[i]} · ${s.name}: ${formatNumber(v, { maximumFractionDigits: 2 })}`}</title>
                </rect>
              );
            }),
          )}
        {(type === 'line' || type === 'area') &&
          data.series.map((s, k) => (
            <g key={k}>
              {type === 'area' &&
                areaPath(s.values, xAt, yAt, zero).map((d, j) => <path key={j} d={d} fill={seriesColor(k)} fillOpacity={0.22} />)}
              {lineSegments(s.values, xAt, yAt).map((d, j) => (
                <path key={j} d={d} fill="none" stroke={seriesColor(k)} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              ))}
              {n <= 40 &&
                s.values.map((v, i) =>
                  v === null || !Number.isFinite(v) ? null : (
                    <circle key={i} cx={xAt(i)} cy={yAt(v)} r={2.5} fill={seriesColor(k)}>
                      <title>{`${data.x[i]} · ${s.name}: ${formatNumber(v, { maximumFractionDigits: 2 })}`}</title>
                    </circle>
                  ),
                )}
            </g>
          ))}
      </svg>
      <Legend data={data} />
      {cut ? (
        <p className="text-[12px] text-ink-500 dark:text-ink-400" data-testid="chart-truncated">
          {[
            full.truncatedSeries ? t('chart.truncatedSeries') : '',
            clipped > 0 ? t('chart.clippedPoints', { shown: n, count: clipped }) : '',
          ]
            .filter(Boolean)
            .join(' ')}
        </p>
      ) : null}
    </figure>
  );
}

function Funnel({ data, title }: { data: ChartData; title?: string }) {
  const { t } = useTranslation('explore');
  const steps = funnelSteps(data);
  const max = Math.max(...steps.map((s) => s.value), 1);
  const summary = t('chart.funnelSummary', {
    title: title ?? t('chart.types.funnel'),
    steps: steps.map((s) => `${s.label} ${formatNumber(s.value)}${s.pctFirst !== null ? ` (${formatPercent(s.pctFirst)})` : ''}`).join(', '),
  });
  return (
    <figure className="space-y-1.5" role="img" aria-label={summary} data-testid="pivot-chart">
      {steps.map((s, i) => (
        <div key={i} className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_auto] items-center gap-2 text-sm">
          <span className="truncate" title={s.label}>
            {s.label}
          </span>
          <svg viewBox="0 0 100 12" preserveAspectRatio="none" className="h-4 w-full rounded bg-ink-100 dark:bg-ink-800" aria-hidden="true">
            <rect x="0" y="0" width={Math.max((s.value / max) * 100, 0.5)} height="12" fill={seriesColor(0)} />
          </svg>
          <span className="tabular-nums text-[13px]">
            {formatNumber(s.value)}
            <span className="ml-2 text-ink-500 dark:text-ink-400">
              {s.pctFirst !== null ? t('chart.ofFirst', { pct: formatPercent(s.pctFirst) }) : ''}
              {s.pctPrev !== null ? ` · ${t('chart.ofPrev', { pct: formatPercent(s.pctPrev) })}` : ''}
            </span>
          </span>
        </div>
      ))}
    </figure>
  );
}
