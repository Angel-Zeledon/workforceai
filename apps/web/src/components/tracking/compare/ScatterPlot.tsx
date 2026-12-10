/**
 * Scatter plot of runs: one point per run, x and y any param or metric
 * (numeric or categorical). Hover or focus a point to read its run and values.
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDecimal } from '@/i18n/format';
import { niceTicks } from '@/components/tracking/chartMath';
import { ChartDataTable } from './ChartDataTable';
import { axisScale, type Cell, type Scale } from './compareData';

export interface ScatterPoint {
  id: string;
  label: string;
  color: string;
  x: Cell;
  y: Cell;
}

const W = 560;
const H = 300;
const PAD = { l: 56, r: 16, t: 12, b: 40 };
const INSET = 0.04;

const inset = (p: number) => INSET + p * (1 - 2 * INSET);
const fmt = (v: Cell) => (v === null ? '-' : typeof v === 'number' ? formatDecimal(v, 4) : v);

function ticksOf(scale: Scale): { pos: number; text: string }[] {
  if (scale.kind === 'categorical')
    return scale.categories.map((c, i) => ({
      pos: scale.categories.length === 1 ? 0.5 : i / (scale.categories.length - 1),
      text: c.length > 12 ? `${c.slice(0, 11)}…` : c,
    }));
  if (scale.min === scale.max) return [{ pos: 0.5, text: formatDecimal(scale.min, 3) }];
  return niceTicks(scale.min, scale.max, 4)
    .filter((v) => v >= scale.min && v <= scale.max)
    .map((v) => ({ pos: (v - scale.min) / (scale.max - scale.min), text: formatDecimal(v, 3) }));
}

export function ScatterPlot({
  title,
  xLabel,
  yLabel,
  points,
}: {
  title: string;
  xLabel: string;
  yLabel: string;
  points: readonly ScatterPoint[];
}) {
  const { t } = useTranslation('reports');
  const uid = useId();
  const [active, setActive] = useState<string | null>(null);

  const xs = axisScale(points.map((p) => p.x));
  const ys = axisScale(points.map((p) => p.y));
  const drawn = points.filter((p) => xs.pos(p.x) !== null && ys.pos(p.y) !== null);
  if (drawn.length === 0) return <p className="text-sm text-ink-500">{t('scatter.empty')}</p>;

  const px = (p: number) => PAD.l + inset(p) * (W - PAD.l - PAD.r);
  const py = (p: number) => PAD.t + (1 - inset(p)) * (H - PAD.t - PAD.b);
  const hit = drawn.find((p) => p.id === active);

  return (
    <figure className="m-0">
      <figcaption className="mb-1 text-sm font-medium">{title}</figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full text-ink-500 dark:text-ink-400"
        role="img"
        aria-labelledby={`${uid}-t`}
        data-testid="scatter-svg"
      >
        <title id={`${uid}-t`}>{t('scatter.aria', { x: xLabel, y: yLabel, n: drawn.length })}</title>
        <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} stroke="currentColor" strokeOpacity={0.4} />
        <line x1={PAD.l} x2={PAD.l} y1={PAD.t} y2={H - PAD.b} stroke="currentColor" strokeOpacity={0.4} />
        {ticksOf(ys).map((tk) => (
          <g key={`y${tk.pos}`}>
            <line x1={PAD.l} x2={W - PAD.r} y1={py(tk.pos)} y2={py(tk.pos)} stroke="currentColor" strokeOpacity={0.12} />
            <text x={PAD.l - 6} y={py(tk.pos) + 3} textAnchor="end" fontSize={10} fill="currentColor">
              {tk.text}
            </text>
          </g>
        ))}
        {ticksOf(xs).map((tk) => (
          <text key={`x${tk.pos}`} x={px(tk.pos)} y={H - PAD.b + 14} textAnchor="middle" fontSize={10} fill="currentColor">
            {tk.text}
          </text>
        ))}
        <text x={(PAD.l + W - PAD.r) / 2} y={H - 6} textAnchor="middle" fontSize={11} fill="currentColor">
          {xLabel}
        </text>
        <text
          transform={`translate(12 ${(PAD.t + H - PAD.b) / 2}) rotate(-90)`}
          textAnchor="middle"
          fontSize={11}
          fill="currentColor"
        >
          {yLabel}
        </text>
        {drawn.map((p) => (
          <circle
            key={p.id}
            data-run-id={p.id}
            cx={px(xs.pos(p.x)!)}
            cy={py(ys.pos(p.y)!)}
            r={active === p.id ? 7 : 5}
            fill={p.color}
            fillOpacity={0.85}
            stroke="white"
            strokeWidth={1}
            tabIndex={0}
            role="img"
            aria-label={`${p.label}: ${fmt(p.x)}, ${fmt(p.y)}`}
            onMouseEnter={() => setActive(p.id)}
            onMouseLeave={() => setActive(null)}
            onFocus={() => setActive(p.id)}
            onBlur={() => setActive(null)}
          >
            <title>{`${p.label}: ${fmt(p.x)}, ${fmt(p.y)}`}</title>
          </circle>
        ))}
      </svg>
      <div className="mt-1 min-h-[1.25rem] text-xs tabular-nums text-ink-600 dark:text-ink-300" aria-live="polite">
        {hit && (
          <span data-testid="scatter-readout">
            {hit.label}: {xLabel} {fmt(hit.x)}, {yLabel} {fmt(hit.y)}
          </span>
        )}
      </div>
      <ChartDataTable
        caption={title}
        columns={[t('chart.run'), xLabel, yLabel]}
        rows={points.map((p) => [p.label, fmt(p.x), fmt(p.y)])}
      />
    </figure>
  );
}
