/**
 * Parallel coordinates: one vertical axis per param / metric, one polyline per
 * run. Numeric axes are linear, categorical axes put each distinct value at an
 * even step. Hover (or focus) a run in the legend or on the chart to highlight it.
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDecimal } from '@/i18n/format';
import { ChartDataTable } from './ChartDataTable';
import { axisScale, type Cell, type Scale } from './compareData';

export interface PCAxis {
  id: string;
  label: string;
  values: readonly Cell[];
}
export interface PCRun {
  id: string;
  label: string;
  color: string;
}

export const PC_W = 720;
export const PC_H = 300;
const PAD = { l: 48, r: 48, t: 44, b: 24 };

/** SVG path of one run; a missing value breaks the line there. */
// eslint-disable-next-line react-refresh/only-export-components
export function runPath(values: readonly (number | null)[], xs: readonly number[]): string {
  const top = PAD.t;
  const h = PC_H - PAD.t - PAD.b;
  let d = '';
  let pen = false;
  values.forEach((pos, i) => {
    if (pos === null) {
      pen = false;
      return;
    }
    d += `${pen ? 'L' : 'M'}${xs[i]!.toFixed(1)},${(top + (1 - pos) * h).toFixed(1)} `;
    pen = true;
  });
  return d.trim();
}

const short = (s: string, n = 16) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

function tickLabels(scale: Scale): { pos: number; text: string }[] {
  if (scale.kind === 'numeric')
    return scale.min === scale.max
      ? [{ pos: 0.5, text: formatDecimal(scale.min, 3) }]
      : [
          { pos: 0, text: formatDecimal(scale.min, 3) },
          { pos: 1, text: formatDecimal(scale.max, 3) },
        ];
  const n = scale.categories.length;
  const every = Math.ceil(n / 6);
  return scale.categories
    .map((c, i) => ({ pos: n === 1 ? 0.5 : i / (n - 1), text: short(c, 10), i }))
    .filter((c) => c.i % every === 0 || c.i === n - 1);
}

export function ParallelCoordinates({
  title,
  runs,
  axes,
}: {
  title: string;
  runs: readonly PCRun[];
  axes: readonly PCAxis[];
}) {
  const { t } = useTranslation('reports');
  const uid = useId();
  const [active, setActive] = useState<string | null>(null);
  if (axes.length < 2 || runs.length === 0) return <p className="text-sm text-ink-500">{t('parallel.needAxes')}</p>;

  const scales = axes.map((a) => axisScale(a.values));
  const xs = axes.map((_, i) => PAD.l + (i / (axes.length - 1)) * (PC_W - PAD.l - PAD.r));
  const h = PC_H - PAD.t - PAD.b;
  const y = (pos: number) => PAD.t + (1 - pos) * h;

  return (
    <figure className="m-0">
      <figcaption className="mb-1 text-sm font-medium">{title}</figcaption>
      <svg
        viewBox={`0 0 ${PC_W} ${PC_H}`}
        className="w-full text-ink-500 dark:text-ink-400"
        role="img"
        aria-labelledby={`${uid}-t`}
        data-testid="parallel-svg"
      >
        <title id={`${uid}-t`}>{t('parallel.aria', { title, runs: runs.length, axes: axes.length })}</title>
        {axes.map((a, i) => (
          <g key={a.id} data-axis={a.id}>
            <line x1={xs[i]} x2={xs[i]} y1={PAD.t} y2={PC_H - PAD.b} stroke="currentColor" strokeOpacity={0.5} />
            <text x={xs[i]} y={PAD.t - 22} textAnchor="middle" fontSize={11} fontWeight={600} fill="currentColor">
              {short(a.label)}
            </text>
            {tickLabels(scales[i]!).map((tk) => (
              <text key={tk.pos} x={xs[i]! + 5} y={y(tk.pos) + 3} fontSize={9} fill="currentColor">
                {tk.text}
              </text>
            ))}
          </g>
        ))}
        {runs.map((r, ri) => {
          const positions = axes.map((a, i) => scales[i]!.pos(a.values[ri] ?? null));
          const dim = active !== null && active !== r.id;
          return (
            <path
              key={r.id}
              data-run-id={r.id}
              d={runPath(positions, xs)}
              fill="none"
              stroke={r.color}
              strokeWidth={active === r.id ? 3 : 1.75}
              strokeOpacity={dim ? 0.12 : 0.9}
              strokeLinejoin="round"
              onMouseEnter={() => setActive(r.id)}
              onMouseLeave={() => setActive(null)}
            />
          );
        })}
      </svg>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-600 dark:text-ink-300">
        {runs.map((r) => (
          <button
            key={r.id}
            type="button"
            className="inline-flex items-center gap-1 rounded px-1 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500"
            aria-pressed={active === r.id}
            onMouseEnter={() => setActive(r.id)}
            onMouseLeave={() => setActive(null)}
            onFocus={() => setActive(r.id)}
            onBlur={() => setActive(null)}
          >
            <span aria-hidden className="inline-block h-2 w-2 rounded-full" style={{ background: r.color }} />
            {r.label}
          </button>
        ))}
      </div>
      <ChartDataTable
        caption={title}
        columns={[t('chart.run'), ...axes.map((a) => a.label)]}
        rows={runs.map((r, ri) => [
          r.label,
          ...axes.map((a) => {
            const v = a.values[ri] ?? null;
            return v === null ? '-' : typeof v === 'number' ? formatDecimal(v, 4) : v;
          }),
        ])}
      />
    </figure>
  );
}
