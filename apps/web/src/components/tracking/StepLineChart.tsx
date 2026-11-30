/**
 * Line chart of one metric over steps; several series (one per run) are drawn
 * on the same axes. Plain SVG (no chart library) so many small charts stay
 * cheap. Hover or focus a point column to read each series' value.
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDecimal } from '@/i18n/format';

export interface ChartSeries {
  label: string;
  points: { step: number; value: number }[];
}

/** Series colours: readable on both themes, distinguishable in order. */
export const SERIES_COLORS = ['#2563eb', '#f59e0b', '#10b981', '#ef4444', '#8b5cf6', '#06b6d4'];

const W = 560;
const H = 220;
const PAD = { l: 46, r: 12, t: 10, b: 26 };

/** Up to `count` round tick values covering [min, max]. */
export function niceTicks(min: number, max: number, count = 4): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [];
  if (min === max) return [min];
  const span = max - min;
  const raw = span / Math.max(1, count);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const first = Math.ceil(min / step) * step;
  const out: number[] = [];
  for (let v = first; v <= max + step * 1e-9; v += step) out.push(Number(v.toPrecision(12)));
  return out;
}

export interface Extent {
  xMin: number;
  xMax: number;
  yMin: number;
  yMax: number;
}

export function extentOf(series: readonly ChartSeries[]): Extent | null {
  let xMin = Infinity;
  let xMax = -Infinity;
  let yMin = Infinity;
  let yMax = -Infinity;
  for (const s of series)
    for (const p of s.points) {
      xMin = Math.min(xMin, p.step);
      xMax = Math.max(xMax, p.step);
      yMin = Math.min(yMin, p.value);
      yMax = Math.max(yMax, p.value);
    }
  if (!Number.isFinite(xMin)) return null;
  if (yMin === yMax) {
    const pad = Math.abs(yMin) * 0.1 || 1;
    yMin -= pad;
    yMax += pad;
  }
  if (xMin === xMax) xMax = xMin + 1;
  return { xMin, xMax, yMin, yMax };
}

/** SVG path of one series in chart coordinates. */
export function pathOf(points: ChartSeries['points'], e: Extent): string {
  const sx = (x: number) => PAD.l + ((x - e.xMin) / (e.xMax - e.xMin)) * (W - PAD.l - PAD.r);
  const sy = (y: number) => PAD.t + (1 - (y - e.yMin) / (e.yMax - e.yMin)) * (H - PAD.t - PAD.b);
  return points.map((p, i) => `${i === 0 ? 'M' : 'L'}${sx(p.step).toFixed(1)},${sy(p.value).toFixed(1)}`).join(' ');
}

export function StepLineChart({ title, series }: { title: string; series: readonly ChartSeries[] }) {
  const { t } = useTranslation('runs');
  const uid = useId();
  const [hover, setHover] = useState<number | null>(null);
  const e = extentOf(series);
  if (!e) return null;

  const sx = (x: number) => PAD.l + ((x - e.xMin) / (e.xMax - e.xMin)) * (W - PAD.l - PAD.r);
  const sy = (y: number) => PAD.t + (1 - (y - e.yMin) / (e.yMax - e.yMin)) * (H - PAD.t - PAD.b);
  const yTicks = niceTicks(e.yMin, e.yMax, 4);
  const xTicks = niceTicks(e.xMin, e.xMax, 5).filter((v) => Number.isInteger(v));
  const steps = [...new Set(series.flatMap((s) => s.points.map((p) => p.step)))].sort((a, b) => a - b);
  const hoverStep = hover === null ? null : steps[hover];
  const valueAt = (s: ChartSeries, step: number) => s.points.find((p) => p.step === step)?.value;

  const moveTo = (clientX: number, rect: DOMRect) => {
    const x = ((clientX - rect.left) / rect.width) * W;
    const target = e.xMin + ((x - PAD.l) / (W - PAD.l - PAD.r)) * (e.xMax - e.xMin);
    let best = 0;
    steps.forEach((s, i) => {
      if (Math.abs(s - target) < Math.abs(steps[best]! - target)) best = i;
    });
    setHover(best);
  };

  return (
    <figure className="m-0">
      <figcaption className="mb-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm font-medium">
        <span>{title}</span>
        {series.length > 1 && (
          <span className="flex flex-wrap gap-x-3 text-xs font-normal text-ink-500 dark:text-ink-400">
            {series.map((s, i) => (
              <span key={`${s.label}-${i}`} className="inline-flex items-center gap-1">
                <span
                  aria-hidden
                  className="inline-block h-2 w-2 rounded-full"
                  style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }}
                />
                {s.label}
              </span>
            ))}
          </span>
        )}
      </figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full text-ink-500 dark:text-ink-400"
        role="img"
        aria-labelledby={`${uid}-t`}
        tabIndex={0}
        onMouseMove={(ev) => moveTo(ev.clientX, ev.currentTarget.getBoundingClientRect())}
        onMouseLeave={() => setHover(null)}
        onFocus={() => setHover(steps.length - 1)}
        onBlur={() => setHover(null)}
        onKeyDown={(ev) => {
          if (ev.key === 'ArrowRight') setHover((h) => Math.min(steps.length - 1, (h ?? -1) + 1));
          if (ev.key === 'ArrowLeft') setHover((h) => Math.max(0, (h ?? steps.length) - 1));
        }}
      >
        <title id={`${uid}-t`}>{t('tracking.chartAria', { metric: title, n: steps.length })}</title>
        {yTicks.map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={sy(v)} y2={sy(v)} stroke="currentColor" strokeOpacity={0.15} />
            <text x={PAD.l - 6} y={sy(v) + 3} textAnchor="end" fontSize={10} fill="currentColor">
              {formatDecimal(v, 3)}
            </text>
          </g>
        ))}
        {xTicks.map((v) => (
          <text key={v} x={sx(v)} y={H - 8} textAnchor="middle" fontSize={10} fill="currentColor">
            {v}
          </text>
        ))}
        {series.map((s, i) => (
          <path
            key={`${s.label}-${i}`}
            d={pathOf(s.points, e)}
            fill="none"
            stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
            strokeWidth={1.75}
            strokeLinejoin="round"
          />
        ))}
        {series.map((s, i) =>
          s.points.length === 1 ? (
            <circle
              key={`dot-${i}`}
              cx={sx(s.points[0]!.step)}
              cy={sy(s.points[0]!.value)}
              r={3}
              fill={SERIES_COLORS[i % SERIES_COLORS.length]}
            />
          ) : null,
        )}
        {hoverStep !== null && (
          <g>
            <line x1={sx(hoverStep)} x2={sx(hoverStep)} y1={PAD.t} y2={H - PAD.b} stroke="currentColor" strokeOpacity={0.4} />
            {series.map((s, i) => {
              const v = valueAt(s, hoverStep);
              return v === undefined ? null : (
                <circle key={i} cx={sx(hoverStep)} cy={sy(v)} r={3.5} fill={SERIES_COLORS[i % SERIES_COLORS.length]} />
              );
            })}
          </g>
        )}
      </svg>
      <div className="mt-1 min-h-[1.25rem] text-xs tabular-nums text-ink-600 dark:text-ink-300" aria-live="polite">
        {hoverStep !== null && (
          <span data-testid="chart-readout">
            {t('tracking.stepLabel', { step: hoverStep })}
            {series.map((s, i) => {
              const v = valueAt(s, hoverStep);
              return v === undefined ? null : (
                <span key={i} className="ml-3 inline-flex items-center gap-1">
                  {series.length > 1 && (
                    <span
                      aria-hidden
                      className="inline-block h-2 w-2 rounded-full"
                      style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }}
                    />
                  )}
                  {series.length > 1 ? `${s.label}: ` : ''}
                  {formatDecimal(v, 4)}
                </span>
              );
            })}
          </span>
        )}
      </div>
    </figure>
  );
}
