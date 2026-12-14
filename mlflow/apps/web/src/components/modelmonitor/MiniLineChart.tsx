/**
 * Small hand-drawn line chart for one monitoring family: one or more series
 * over the windows, gaps where a window has no value, hollow dots for windows
 * that are still provisional (real answers may still arrive).
 */
import { useTranslation } from 'react-i18next';
import { formatNumber } from '@/i18n/format';

export interface ChartSeries {
  key: string;
  label: string;
  values: Array<number | null | undefined>;
}

const COLORS = ['#38bdf8', '#f97316', '#22c55e', '#a78bfa', '#f43f5e'];
const W = 320;
const H = 130;
const PAD = { l: 40, r: 8, t: 8, b: 22 };

export function MiniLineChart({
  title,
  series,
  labels,
  provisional,
  fixedRange,
  percent = false,
}: {
  title: string;
  series: ChartSeries[];
  /** One short label per window (the same length as every series). */
  labels: string[];
  /** True for windows whose performance is not final yet. */
  provisional?: boolean[];
  /** Lock the vertical range, e.g. [0, 1] for rates and scores. */
  fixedRange?: [number, number];
  percent?: boolean;
}) {
  const { t } = useTranslation('modelmonitor');
  const all = series.flatMap((s) => s.values).filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  if (all.length === 0) {
    return (
      <p className="text-[12.5px] text-ink-500 dark:text-ink-400" data-testid="chart-empty">
        {t('dashboard.noData')}
      </p>
    );
  }
  const n = labels.length;
  const lo = fixedRange ? fixedRange[0] : Math.min(0, ...all);
  let hi = fixedRange ? fixedRange[1] : Math.max(...all);
  if (hi === lo) hi = lo + 1;
  const px = (i: number) => PAD.l + (n <= 1 ? 0.5 : i / (n - 1)) * (W - PAD.l - PAD.r);
  const py = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
  const fmt = (v: number) =>
    percent ? formatNumber(v, { style: 'percent', maximumFractionDigits: 0 }) : formatNumber(v, { maximumSignificantDigits: 3 });
  const last = series.map((s) => {
    const v = [...s.values].reverse().find((x): x is number => typeof x === 'number');
    return `${s.label}: ${v === undefined ? '-' : fmt(v)}`;
  });
  return (
    <figure className="m-0" data-testid="mini-chart">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`${title}. ${last.join('; ')}`}
        className="h-auto w-full text-ink-500 dark:text-ink-400"
      >
        {[0, 0.5, 1].map((f) => {
          const v = lo + f * (hi - lo);
          return (
            <g key={f}>
              <line x1={PAD.l} x2={W - PAD.r} y1={py(v)} y2={py(v)} stroke="currentColor" opacity="0.18" />
              <text x={PAD.l - 5} y={py(v) + 3.5} textAnchor="end" fontSize="10" fill="currentColor">
                {fmt(v)}
              </text>
            </g>
          );
        })}
        {series.map((s, si) => {
          const color = COLORS[si % COLORS.length];
          let d = '';
          let pen = false;
          s.values.forEach((v, i) => {
            if (typeof v !== 'number' || !Number.isFinite(v)) {
              pen = false;
              return;
            }
            d += `${pen ? 'L' : 'M'}${px(i).toFixed(1)},${py(v).toFixed(1)} `;
            pen = true;
          });
          return (
            <g key={s.key}>
              <path d={d} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" />
              {s.values.map((v, i) =>
                typeof v === 'number' && Number.isFinite(v) ? (
                  <circle
                    key={i}
                    cx={px(i)}
                    cy={py(v)}
                    r={n > 40 ? 1.8 : 3}
                    stroke={color}
                    strokeWidth="1.6"
                    className={provisional?.[i] ? 'fill-white dark:fill-ink-900' : undefined}
                    fill={provisional?.[i] ? undefined : color}
                    data-provisional={provisional?.[i] ? 'true' : undefined}
                  />
                ) : null,
              )}
            </g>
          );
        })}
        <text x={PAD.l} y={H - 6} textAnchor="start" fontSize="10" fill="currentColor">
          {labels[0]}
        </text>
        <text x={W - PAD.r} y={H - 6} textAnchor="end" fontSize="10" fill="currentColor">
          {labels[n - 1]}
        </text>
      </svg>
      {series.length > 1 && (
        <figcaption className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11.5px] text-ink-600 dark:text-ink-300">
          {series.map((s, si) => (
            <span key={s.key} className="inline-flex items-center gap-1">
              <span className="inline-block h-2 w-2 rounded-full" style={{ background: COLORS[si % COLORS.length] }} aria-hidden />
              {s.label}
            </span>
          ))}
        </figcaption>
      )}
    </figure>
  );
}
