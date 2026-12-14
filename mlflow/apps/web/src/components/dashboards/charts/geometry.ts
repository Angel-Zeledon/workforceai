/** Pure SVG geometry of the hand-written dashboard charts (no chart library). */
import type { PanelResult } from '@/api/dashboardTypes';

export const W = 320;
export const H = 150;
export const PAD = { l: 38, r: 8, t: 8, b: 20 };

export interface SeriesData {
  labels: string[];
  series: Array<{ name: string; values: Array<number | null> }>;
}

/** Labels (first column) and every numeric series of a chart panel. */
export function seriesData(p: Pick<PanelResult, 'columns' | 'rows' | 'series'>): SeriesData {
  const cols = p.columns ?? [];
  const rows = p.rows ?? [];
  const names = (p.series ?? []).filter((s) => cols.includes(s));
  return {
    labels: rows.map((r) => String(r[0] ?? '')),
    series: names.map((name) => {
      const i = cols.indexOf(name);
      return { name, values: rows.map((r) => (typeof r[i] === 'number' && Number.isFinite(r[i]) ? (r[i] as number) : null)) };
    }),
  };
}

export interface Domain {
  lo: number;
  hi: number;
}

/** Value range that always contains zero (bars, areas) or is padded around the data (lines, scatter). */
export function domainOf(values: ReadonlyArray<number | null | undefined>, includeZero: boolean): Domain {
  const v = values.filter((x): x is number => typeof x === 'number' && Number.isFinite(x));
  if (!v.length) return { lo: 0, hi: 1 };
  let lo = Math.min(...v);
  let hi = Math.max(...v);
  if (includeZero) {
    lo = Math.min(0, lo);
    hi = Math.max(0, hi);
  }
  if (hi === lo) return { lo: includeZero ? Math.min(0, lo) : lo - 1, hi: hi + 1 };
  if (!includeZero) {
    const pad = (hi - lo) * 0.08;
    lo -= pad;
    hi += pad;
  }
  return { lo, hi };
}

export function scale(v: number, d: Domain, from: number, to: number): number {
  return from + ((v - d.lo) / (d.hi - d.lo || 1)) * (to - from);
}

/** Centre x of category `i` of `n` between the plot edges. */
export function bandCenter(i: number, n: number, left = PAD.l, right = W - PAD.r): number {
  const w = (right - left) / Math.max(1, n);
  return left + w * (i + 0.5);
}

/** Line points through the categories (nulls break the line into segments). */
export function lineSegments(values: ReadonlyArray<number | null>, d: Domain, n: number, point = true): string[] {
  const segs: string[] = [];
  let cur: string[] = [];
  values.forEach((v, i) => {
    if (v === null) {
      if (cur.length) segs.push(cur.join(' '));
      cur = [];
      return;
    }
    const x = point ? bandCenter(i, n) : PAD.l + (i / Math.max(1, n - 1)) * (W - PAD.l - PAD.r);
    cur.push(`${x.toFixed(1)},${scale(v, d, H - PAD.b, PAD.t).toFixed(1)}`);
  });
  if (cur.length) segs.push(cur.join(' '));
  return segs;
}

/** Closed area path between a line (top points) and a baseline (bottom points, same x order, drawn backwards). */
export function areaPath(top: ReadonlyArray<[number, number]>, bottom: ReadonlyArray<[number, number]>): string {
  if (!top.length) return '';
  const f = (p: [number, number]) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`;
  return `M ${top.map(f).join(' L ')} L ${[...bottom].reverse().map(f).join(' L ')} Z`;
}

export interface StackLayer {
  name: string;
  /** Per category: [low, high] of the layer in value space. */
  spans: Array<[number, number]>;
}

/** Stacked layers; positives stack up from zero, negatives down. */
export function stackLayers(data: SeriesData): StackLayer[] {
  const n = data.labels.length;
  const pos = new Array<number>(n).fill(0);
  const neg = new Array<number>(n).fill(0);
  return data.series.map((s) => ({
    name: s.name,
    spans: s.values.map((raw, i): [number, number] => {
      const v = raw ?? 0;
      if (v >= 0) {
        const lo = pos[i] as number;
        pos[i] = lo + v;
        return [lo, lo + v];
      }
      const hi = neg[i] as number;
      neg[i] = hi + v;
      return [hi + v, hi];
    }),
  }));
}

/** At most `max` x tick indexes, spread over `n` categories (always the first and last). */
export function tickIndexes(n: number, max = 6): number[] {
  if (n <= max) return Array.from({ length: n }, (_, i) => i);
  const out = new Set<number>([0, n - 1]);
  for (let k = 1; k < max - 1; k += 1) out.add(Math.round((k * (n - 1)) / (max - 1)));
  return [...out].sort((a, b) => a - b);
}

/** Short axis number. */
export function shortNumber(v: number, locale: string): string {
  try {
    return new Intl.NumberFormat(locale, { notation: Math.abs(v) >= 10000 ? 'compact' : 'standard', maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 2 }).format(v);
  } catch {
    return String(v);
  }
}

// ───────────────────────────── gauge

/** A half-circle arc of radius `r` centred on (cx, cy), from the left (fraction 0) to `fraction`. */
export function gaugeArc(fraction: number, cx = 100, cy = 100, r = 80): string {
  const f = Math.min(1, Math.max(0, Number.isFinite(fraction) ? fraction : 0));
  if (f <= 0) return '';
  const a = Math.PI * (1 - f);
  const x = cx + r * Math.cos(a);
  const y = cy - r * Math.sin(a);
  return `M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${x.toFixed(2)} ${y.toFixed(2)}`;
}

export function gaugeFraction(value: number | string | null | undefined, min: number, max: number): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || max <= min) return 0;
  return Math.min(1, Math.max(0, (value - min) / (max - min)));
}

// ───────────────────────────── funnel

/** Bar widths (0..1) of a funnel: relative to the first step (steps larger than it are capped at 1). */
export function funnelWidths(steps: ReadonlyArray<{ value: number }>): number[] {
  const first = steps[0]?.value ?? 0;
  const top = Math.max(first, ...steps.map((s) => s.value), 0) || 1;
  return steps.map((s) => Math.max(0.02, Math.min(1, s.value / top)));
}

// ───────────────────────────── scatter

export interface ScatterBox {
  x: Domain;
  y: Domain;
}
export function scatterBox(points: ReadonlyArray<{ x: number; y: number }>): ScatterBox {
  return { x: domainOf(points.map((p) => p.x), false), y: domainOf(points.map((p) => p.y), false) };
}
