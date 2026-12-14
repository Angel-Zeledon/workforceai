/** Geometry and helpers of the step line chart (no React, so the component file only exports components). */

export interface ChartSeries {
  label: string;
  points: { step: number; value: number }[];
}

/** Series colours: readable on both themes, distinguishable in order. */
export const SERIES_COLORS = [
  '#2563eb',
  '#f59e0b',
  '#10b981',
  '#ef4444',
  '#8b5cf6',
  '#06b6d4',
  '#ec4899',
  '#84cc16',
  '#f97316',
  '#14b8a6',
  '#6366f1',
  '#a16207',
  '#be123c',
  '#0369a1',
  '#65a30d',
  '#c026d3',
  '#475569',
  '#0d9488',
  '#d97706',
  '#7c3aed',
];

/** Colour of the i-th series (wraps after 20). */
export const seriesColor = (i: number): string => SERIES_COLORS[i % SERIES_COLORS.length]!;

export const W = 560;
export const H = 220;
export const PAD = { l: 46, r: 12, t: 10, b: 26 };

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

export type XMode = 'step' | 'time' | 'relative';

/**
 * Exponential moving average with the start bias removed, so the first points
 * are not dragged to zero. `smoothing` is the weight of the past (0 = raw).
 */
export function emaPoints(points: ChartSeries['points'], smoothing: number): ChartSeries['points'] {
  const w = Math.min(0.99, Math.max(0, smoothing));
  if (w === 0) return points;
  let acc = 0;
  let n = 0;
  return points.map((p) => {
    acc = acc * w + p.value * (1 - w);
    n += 1;
    return { step: p.step, value: acc / (1 - w ** n) };
  });
}

/** Points a log axis can draw (the logarithm of zero or less does not exist). */
export function positivePoints(points: ChartSeries['points']): ChartSeries['points'] {
  return points.filter((p) => p.value > 0);
}

/** Tick exponents of a log axis over [min, max] (both already log10 values). */
export function logTicks(min: number, max: number): number[] {
  const lo = Math.ceil(min - 1e-9);
  const hi = Math.floor(max + 1e-9);
  if (hi - lo >= 1) {
    const stride = Math.max(1, Math.ceil((hi - lo + 1) / 5));
    const out: number[] = [];
    for (let e = lo; e <= hi; e += stride) out.push(e + 0); // + 0 turns -0 into 0
    return out;
  }
  return niceTicks(min, max, 4);
}

/** Label of a y tick: plain for ordinary values, exponent notation for very small or large ones. */
export function formatTickValue(v: number): string {
  if (v === 0) return '0';
  const a = Math.abs(v);
  if (a >= 1e5 || a < 1e-3) return v.toExponential(0).replace('e+', 'e');
  return String(Number(v.toPrecision(3)));
}

const pad2 = (n: number) => String(n).padStart(2, '0');

/** Seconds as a compact elapsed time: `45s`, `3m 05s`, `2h 10m`. */
export function formatElapsed(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${pad2(s % 60)}s`;
  return `${Math.floor(m / 60)}h ${pad2(m % 60)}m`;
}

/**
 * Tick / readout text of an x value: the step, a clock time (epoch milliseconds;
 * with the date when the chart spans more than a day) or the elapsed time
 * (seconds since the first point).
 */
export function formatXValue(v: number, mode: XMode, spanMs = 0): string {
  if (mode === 'step') return String(v);
  if (mode === 'relative') return formatElapsed(v);
  const d = new Date(v);
  const clock = `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
  return spanMs > 86_400_000 ? `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${clock.slice(0, 5)}` : clock;
}

export function extentOf(series: readonly ChartSeries[], logY = false): Extent | null {
  let xMin = Infinity;
  let xMax = -Infinity;
  let yMin = Infinity;
  let yMax = -Infinity;
  for (const s of series)
    for (const p of s.points) {
      if (logY && !(p.value > 0)) continue;
      const y = logY ? Math.log10(p.value) : p.value;
      xMin = Math.min(xMin, p.step);
      xMax = Math.max(xMax, p.step);
      yMin = Math.min(yMin, y);
      yMax = Math.max(yMax, y);
    }
  if (!Number.isFinite(xMin)) return null;
  if (yMin === yMax) {
    const pad = logY ? 0.5 : Math.abs(yMin) * 0.1 || 1;
    yMin -= pad;
    yMax += pad;
  }
  if (xMin === xMax) xMax = xMin + 1;
  return { xMin, xMax, yMin, yMax };
}

/** SVG path of one series in chart coordinates. */
export function pathOf(points: ChartSeries['points'], e: Extent, logY = false): string {
  const sx = (x: number) => PAD.l + ((x - e.xMin) / (e.xMax - e.xMin)) * (W - PAD.l - PAD.r);
  const sy = (y: number) => PAD.t + (1 - (y - e.yMin) / (e.yMax - e.yMin)) * (H - PAD.t - PAD.b);
  const drawn = logY ? positivePoints(points) : points;
  return drawn
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${sx(p.step).toFixed(1)},${sy(logY ? Math.log10(p.value) : p.value).toFixed(1)}`)
    .join(' ');
}
