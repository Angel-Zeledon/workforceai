/** Dependency-free SVG chart: line, scatter, bar, step and band series with axes, ticks, legend and log axes. */
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { PlotBlock } from '@/api/science';
import { ChartTextAlternative } from '@/components/ChartTextAlternative';
import { logTicks, niceTicks, pad, scale, usable, type Axis } from './chartMath';
import { fmtNum, langOf, loc } from './localized';

// eslint-disable-next-line react-refresh/only-export-components
export const SERIES_COLORS = ['#3b82f6', '#ef4444', '#10b981', '#f59e0b', '#8b5cf6', '#06b6d4', '#ec4899', '#84cc16'];
const W = 640;
const H = 340;
const M = { l: 62, r: 16, t: 12, b: 46 };

function extent(values: number[], log: boolean): [number, number] {
  let lo = Infinity;
  let hi = -Infinity;
  for (const v of values) {
    if (!usable(v, log)) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return [lo, hi];
}

export function PlotChart({ block }: { block: PlotBlock }) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const clip = useId().replace(/:/g, '');
  const xLog = !!block.x_log;
  const yLog = !!block.y_log;
  const title = loc(block.title, lang) || t('plot.untitled');
  const xLabel = loc(block.x_label, lang);
  const yLabel = loc(block.y_label, lang);
  const series = block.series.map((s, i) => ({ ...s, label: loc(s.name, lang) || t('plot.seriesN', { n: i + 1 }), color: SERIES_COLORS[i % SERIES_COLORS.length]! }));

  const xs = series.flatMap((s) => s.x);
  const ys = series.flatMap((s) => [...s.y, ...(s.y_lo ?? []), ...(s.y_hi ?? [])]);
  const hasBars = series.some((s) => s.kind === 'bar');
  let [x0, x1] = extent(xs, xLog);
  let [y0, y1] = extent(ys, yLog);
  if (hasBars && !yLog) {
    y0 = Math.min(y0, 0);
    y1 = Math.max(y1, 0);
  }
  if (hasBars && !xLog && Number.isFinite(x0)) {
    const sorted = [...new Set(xs.filter((v) => Number.isFinite(v)))].sort((a, b) => a - b);
    const gap = sorted.length > 1 ? Math.min(...sorted.slice(1).map((v, i) => v - sorted[i]!)) : 1;
    x0 -= gap / 2;
    x1 += gap / 2;
  }
  if (!Number.isFinite(x0) || !Number.isFinite(y0)) {
    return <p className="text-sm text-ink-500 dark:text-ink-400">{t('plot.empty')}</p>;
  }
  [x0, x1] = hasBars && !xLog ? [x0, x1] : pad(x0, x1, xLog);
  [y0, y1] = hasBars && !yLog ? [y0, y1 === 0 ? 1 : y1 + (y1 - y0) * 0.04] : pad(y0, y1, yLog);
  const ax: Axis = { min: x0, max: x1, log: xLog };
  const ay: Axis = { min: y0, max: y1, log: yLog };
  const px = (v: number) => scale(v, ax, M.l, W - M.r);
  const py = (v: number) => scale(v, ay, H - M.b, M.t);
  const xt = xLog ? logTicks(x0, x1).filter((v) => v >= x0 && v <= x1) : niceTicks(x0, x1, 6);
  const yt = yLog ? logTicks(y0, y1).filter((v) => v >= y0 && v <= y1) : niceTicks(y0, y1, 5);
  const baseY = yLog ? H - M.b : py(Math.min(Math.max(0, y0), y1));
  const nBars = series.filter((s) => s.kind === 'bar').length;

  const path = (s: (typeof series)[number], step: boolean) => {
    let d = '';
    let pen = false;
    let prevY = 0;
    s.x.forEach((x, i) => {
      const y = s.y[i];
      if (!usable(x, xLog) || !usable(y, yLog)) {
        pen = false;
        return;
      }
      const X = px(x);
      const Y = py(y);
      if (!pen) d += `M${X.toFixed(1)} ${Y.toFixed(1)}`;
      else d += step ? `L${X.toFixed(1)} ${prevY.toFixed(1)}L${X.toFixed(1)} ${Y.toFixed(1)}` : `L${X.toFixed(1)} ${Y.toFixed(1)}`;
      prevY = Y;
      pen = true;
    });
    return d;
  };

  const traces = series.map((s) => ({
    type: s.kind === 'bar' ? 'bar' : 'scatter',
    mode: s.kind === 'scatter' ? 'markers' : 'lines',
    name: s.label,
    x: s.x,
    y: s.y,
    ...(s.kind === 'band' ? { hoverinfo: 'skip' } : {}),
  }));
  const layout = { title, xaxis: { title: xLabel }, yaxis: { title: yLabel } };

  return (
    <ChartTextAlternative data={traces} layout={layout} title={title} labelHeader={xLabel || undefined} valueHeader={yLabel || undefined} className="text-ink-600 dark:text-ink-300">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full max-w-3xl" role="presentation" data-testid="science-plot">
        <defs>
          <clipPath id={clip}>
            <rect x={M.l} y={M.t} width={W - M.l - M.r} height={H - M.t - M.b} />
          </clipPath>
        </defs>
        {yt.map((v) => (
          <g key={`y${v}`}>
            <line x1={M.l} x2={W - M.r} y1={py(v)} y2={py(v)} className="stroke-ink-200 dark:stroke-ink-700" strokeWidth={1} />
            <text x={M.l - 6} y={py(v)} textAnchor="end" dominantBaseline="middle" fontSize={10} fill="currentColor">
              {fmtNum(v)}
            </text>
          </g>
        ))}
        {xt.map((v) => (
          <g key={`x${v}`}>
            <line x1={px(v)} x2={px(v)} y1={H - M.b} y2={H - M.b + 4} stroke="currentColor" strokeWidth={1} />
            <text x={px(v)} y={H - M.b + 16} textAnchor="middle" fontSize={10} fill="currentColor">
              {fmtNum(v)}
            </text>
          </g>
        ))}
        <line x1={M.l} x2={W - M.r} y1={H - M.b} y2={H - M.b} stroke="currentColor" strokeWidth={1} />
        <line x1={M.l} x2={M.l} y1={M.t} y2={H - M.b} stroke="currentColor" strokeWidth={1} />
        {xLabel ? (
          <text x={(M.l + W - M.r) / 2} y={H - 6} textAnchor="middle" fontSize={11} fill="currentColor">
            {xLabel}
          </text>
        ) : null}
        {yLabel ? (
          <text transform={`translate(12 ${(M.t + H - M.b) / 2}) rotate(-90)`} textAnchor="middle" fontSize={11} fill="currentColor">
            {yLabel}
          </text>
        ) : null}
        <g clipPath={`url(#${clip})`}>
          {series.map((s, si) => {
            if (s.kind === 'band') {
              const lo = s.y_lo ?? s.y;
              const hi = s.y_hi ?? s.y;
              const idx = s.x.map((_, i) => i).filter((i) => usable(s.x[i], xLog) && usable(lo[i], yLog) && usable(hi[i], yLog));
              if (idx.length < 2) return null;
              const up = idx.map((i) => `${px(s.x[i]!).toFixed(1)},${py(hi[i]!).toFixed(1)}`);
              const down = [...idx].reverse().map((i) => `${px(s.x[i]!).toFixed(1)},${py(lo[i]!).toFixed(1)}`);
              return <polygon key={si} points={[...up, ...down].join(' ')} fill={s.color} fillOpacity={0.2} stroke="none" />;
            }
            if (s.kind === 'scatter') {
              return (
                <g key={si} fill={s.color}>
                  {s.x.map((x, i) =>
                    usable(x, xLog) && usable(s.y[i], yLog) ? <circle key={i} cx={px(x)} cy={py(s.y[i]!)} r={3} /> : null,
                  )}
                </g>
              );
            }
            if (s.kind === 'bar') {
              const bi = series.filter((o) => o.kind === 'bar').indexOf(s);
              const sorted = [...new Set(s.x)].sort((a, b) => a - b);
              const gap = sorted.length > 1 ? Math.min(...sorted.slice(1).map((v, i) => v - sorted[i]!)) : 1;
              const full = Math.abs(px(x0 + gap) - px(x0)) * 0.8;
              const bw = full / nBars;
              return (
                <g key={si} fill={s.color}>
                  {s.x.map((x, i) => {
                    const y = s.y[i];
                    if (!usable(x, xLog) || !usable(y, yLog)) return null;
                    const top = py(y);
                    return <rect key={i} x={px(x) - full / 2 + bi * bw} y={Math.min(top, baseY)} width={Math.max(1, bw - 1)} height={Math.abs(baseY - top)} />;
                  })}
                </g>
              );
            }
            return <path key={si} d={path(s, s.kind === 'step')} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" />;
          })}
        </g>
      </svg>
      <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs" aria-label={t('plot.legend')}>
        {series.map((s, i) => (
          <li key={i} className="inline-flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} aria-hidden />
            {s.label}
          </li>
        ))}
      </ul>
    </ChartTextAlternative>
  );
}
