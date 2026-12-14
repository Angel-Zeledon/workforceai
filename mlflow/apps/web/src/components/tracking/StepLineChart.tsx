/**
 * Line chart of one metric over steps; several series (one per run) are drawn
 * on the same axes. Plain SVG (no chart library) so many small charts stay
 * cheap. Hover or focus a point column to read each series' value.
 */
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDecimal } from '@/i18n/format';
import {
  H,
  PAD,
  SERIES_COLORS,
  W,
  emaPoints,
  extentOf,
  formatTickValue,
  formatXValue,
  logTicks,
  niceTicks,
  pathOf,
  type ChartSeries,
  type XMode,
} from './chartMath';

export interface StepLineChartProps {
  title: string;
  /** For `xMode` "time" the point `step` is the epoch in ms, for "relative" the seconds since the start. */
  series: readonly ChartSeries[];
  /** Moving-average weight of the past, 0 (raw, default) to 0.99. The raw line stays as a faint trace. */
  smoothing?: number;
  /** Logarithmic y axis; values of zero or less are not drawn. */
  logY?: boolean;
  /** What the x values are (default "step"); only changes tick and readout text. */
  xMode?: XMode;
}

export function StepLineChart({ title, series: raw, smoothing = 0, logY = false, xMode = 'step' }: StepLineChartProps) {
  const { t } = useTranslation('runs');
  const { t: tt } = useTranslation('tracking');
  const uid = useId();
  const [hover, setHover] = useState<number | null>(null);
  const smooth = smoothing > 0;
  const series = smooth ? raw.map((s) => ({ ...s, points: emaPoints(s.points, smoothing) })) : raw;
  const e = extentOf(raw, logY);
  if (!e)
    return logY ? (
      <p className="text-xs text-ink-500">
        {title}: {tt('chart.noPositive')}
      </p>
    ) : null;

  const logMap = (v: number) => (logY ? Math.log10(v) : v);
  const fmtX = (v: number) => formatXValue(v, xMode, e.xMax - e.xMin);
  const sx = (x: number) => PAD.l + ((x - e.xMin) / (e.xMax - e.xMin)) * (W - PAD.l - PAD.r);
  const sy = (y: number) => PAD.t + (1 - (logMap(y) - e.yMin) / (e.yMax - e.yMin)) * (H - PAD.t - PAD.b);
  const yTicks = logY ? logTicks(e.yMin, e.yMax).map((v) => 10 ** v) : niceTicks(e.yMin, e.yMax, 4);
  const xTicks = niceTicks(e.xMin, e.xMax, xMode === 'step' ? 5 : 4).filter((v) => xMode !== 'step' || Number.isInteger(v));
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
              {logY ? formatTickValue(v) : formatDecimal(v, 3)}
            </text>
          </g>
        ))}
        {xTicks.map((v) => (
          <text key={v} x={sx(v)} y={H - 8} textAnchor="middle" fontSize={10} fill="currentColor">
            {fmtX(v)}
          </text>
        ))}
        {smooth &&
          raw.map((s, i) => (
            <path
              key={`raw-${s.label}-${i}`}
              d={pathOf(s.points, e, logY)}
              fill="none"
              stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
              strokeWidth={1}
              strokeOpacity={0.25}
              strokeLinejoin="round"
            />
          ))}
        {series.map((s, i) => (
          <path
            key={`${s.label}-${i}`}
            d={pathOf(s.points, e, logY)}
            fill="none"
            stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
            strokeWidth={1.75}
            strokeLinejoin="round"
          />
        ))}
        {series.map((s, i) =>
          s.points.length === 1 && (!logY || s.points[0]!.value > 0) ? (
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
              return v === undefined || (logY && v <= 0) ? null : (
                <circle key={i} cx={sx(hoverStep)} cy={sy(v)} r={3.5} fill={SERIES_COLORS[i % SERIES_COLORS.length]} />
              );
            })}
          </g>
        )}
      </svg>
      <div className="mt-1 min-h-[1.25rem] text-xs tabular-nums text-ink-600 dark:text-ink-300" aria-live="polite">
        {hoverStep !== null && (
          <span data-testid="chart-readout">
            {xMode === 'step' ? t('tracking.stepLabel', { step: hoverStep }) : fmtX(hoverStep)}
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
