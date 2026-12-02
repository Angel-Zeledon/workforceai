/** Geometry and helpers of the step line chart (no React, so the component file only exports components). */

export interface ChartSeries {
  label: string;
  points: { step: number; value: number }[];
}

/** Series colours: readable on both themes, distinguishable in order. */
export const SERIES_COLORS = ['#2563eb', '#f59e0b', '#10b981', '#ef4444', '#8b5cf6', '#06b6d4'];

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
