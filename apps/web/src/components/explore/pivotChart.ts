/**
 * Pure helpers behind the hand-written SVG charts of Explore and the semantic-model preview:
 * scales, stacking, label thinning, line segments, funnel steps and the "which chart fits this
 * result" rule. No DOM, so they are tested directly.
 */
import type { PivotResult } from '@/api/pivot';

export type ChartType = 'bar' | 'line' | 'stacked_bar' | 'area';
export const CHART_TYPES: ChartType[] = ['bar', 'line', 'stacked_bar', 'area'];

export const isChartType = (v: unknown): v is ChartType => typeof v === 'string' && (CHART_TYPES as string[]).includes(v);

export interface ChartSeries {
  name: string;
  values: Array<number | null>;
}

/** What the chart draws: one label per point and one or more numeric series. */
export interface ChartData {
  x: string[];
  xKind: string;
  series: ChartSeries[];
  truncatedSeries?: boolean;
  /** The values are 0..1 fractions shown as percentages. */
  percent?: boolean;
}

/** Colours that read on a light and on a dark background. */
export const SERIES_COLORS = [
  '#3b82f6',
  '#f59e0b',
  '#10b981',
  '#a855f7',
  '#ef4444',
  '#06b6d4',
  '#ec4899',
  '#84cc16',
  '#6366f1',
  '#f97316',
  '#14b8a6',
  '#64748b',
];

export const seriesColor = (i: number): string => SERIES_COLORS[i % SERIES_COLORS.length]!;

/** Most points drawn per kind: bars get unreadable much sooner than a line. */
export const MAX_BAR_POINTS = 60;
export const MAX_LINE_POINTS = 200;

export const maxPointsFor = (type: ChartType): number => (type === 'line' || type === 'area' ? MAX_LINE_POINTS : MAX_BAR_POINTS);

/** The data cut to what the type can show; `clipped` is how many points were left out. */
export function clipPoints(data: ChartData, type: ChartType): { data: ChartData; clipped: number } {
  const max = maxPointsFor(type);
  if (data.x.length <= max) return { data, clipped: 0 };
  return {
    data: { ...data, x: data.x.slice(0, max), series: data.series.map((s) => ({ ...s, values: s.values.slice(0, max) })) },
    clipped: data.x.length - max,
  };
}

export interface Scale {
  min: number;
  max: number;
  ticks: number[];
}

/** A zero-based axis with round tick values. */
export function niceScale(lo: number, hi: number, target = 5): Scale {
  let min = Math.min(lo, 0);
  let max = Math.max(hi, 0);
  if (!Number.isFinite(min) || !Number.isFinite(max)) {
    min = 0;
    max = 1;
  }
  if (min === max) max = min + 1;
  const raw = (max - min) / Math.max(target, 1);
  const pow = 10 ** Math.floor(Math.log10(raw));
  const f = raw / pow;
  const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * pow;
  const niceMin = Math.floor(min / step) * step;
  const niceMax = Math.ceil(max / step) * step;
  const n = Math.round((niceMax - niceMin) / step);
  const ticks = Array.from({ length: n + 1 }, (_, i) => Number((niceMin + i * step).toFixed(10)));
  return { min: ticks[0]!, max: ticks[ticks.length - 1]!, ticks };
}

export interface Stacked {
  y0: number;
  y1: number;
}

/** Cumulative bases of each series at each point; negatives stack downwards from zero. */
export function stackLayout(series: ChartSeries[], points: number): Stacked[][] {
  const out: Stacked[][] = series.map(() => []);
  for (let i = 0; i < points; i++) {
    let pos = 0;
    let neg = 0;
    series.forEach((s, k) => {
      const v = s.values[i] ?? 0;
      if (v >= 0) {
        out[k]!.push({ y0: pos, y1: pos + v });
        pos += v;
      } else {
        out[k]!.push({ y0: neg, y1: neg + v });
        neg += v;
      }
    });
  }
  return out;
}

/** Lowest and highest value the axis must cover (stacked: the stack totals). */
export function valueRange(series: ChartSeries[], points: number, stacked: boolean): { lo: number; hi: number } {
  let lo = 0;
  let hi = 0;
  if (stacked) {
    for (const col of stackLayout(series, points)) {
      for (const s of col) {
        lo = Math.min(lo, s.y0, s.y1);
        hi = Math.max(hi, s.y0, s.y1);
      }
    }
    return { lo, hi };
  }
  for (const s of series) {
    for (const v of s.values.slice(0, points)) {
      if (v === null || !Number.isFinite(v)) continue;
      lo = Math.min(lo, v);
      hi = Math.max(hi, v);
    }
  }
  return { lo, hi };
}

/** Indices of the x labels to print so they never touch: at most `max`, always the first. */
export function labelIndices(count: number, max = 10): Set<number> {
  if (count <= max) return new Set(Array.from({ length: count }, (_, i) => i));
  const step = Math.ceil(count / max);
  const out = new Set<number>();
  for (let i = 0; i < count; i += step) out.add(i);
  return out;
}

/** Connected pieces of a line: a missing value breaks it, a lone value is a dot. */
export function lineSegments(values: Array<number | null>, xAt: (i: number) => number, yAt: (v: number) => number): string[] {
  const out: string[] = [];
  let cur: string[] = [];
  const flush = () => {
    if (cur.length) out.push(cur.join(' '));
    cur = [];
  };
  values.forEach((v, i) => {
    if (v === null || !Number.isFinite(v)) {
      flush();
      return;
    }
    cur.push(`${cur.length ? 'L' : 'M'}${round(xAt(i))} ${round(yAt(v))}`);
  });
  flush();
  return out;
}

/** A filled area under a line segment list down to `baseline`. */
export function areaPath(values: Array<number | null>, xAt: (i: number) => number, yAt: (v: number) => number, baseline: number): string[] {
  const out: string[] = [];
  let run: Array<[number, number]> = [];
  const flush = () => {
    if (run.length > 1) {
      const top = run.map(([x, y], k) => `${k ? 'L' : 'M'}${round(x)} ${round(y)}`).join(' ');
      out.push(`${top} L${round(run[run.length - 1]![0])} ${round(baseline)} L${round(run[0]![0])} ${round(baseline)} Z`);
    }
    run = [];
  };
  values.forEach((v, i) => {
    if (v === null || !Number.isFinite(v)) {
      flush();
      return;
    }
    run.push([xAt(i), yAt(v)]);
  });
  flush();
  return out;
}

const round = (n: number): number => Math.round(n * 10) / 10;

export interface FunnelStep {
  label: string;
  value: number;
  /** Share of the first step (0..1), null when the first step is empty. */
  pctFirst: number | null;
  /** Share of the previous step (0..1); null for the first step or an empty previous one. */
  pctPrev: number | null;
}

export function funnelSteps(data: ChartData): FunnelStep[] {
  const values = data.series[0]?.values ?? [];
  const first = values[0] ?? 0;
  return data.x.map((label, i) => {
    const value = values[i] ?? 0;
    const prev = i > 0 ? (values[i - 1] ?? 0) : null;
    return {
      label,
      value,
      pctFirst: first > 0 ? value / first : null,
      pctPrev: prev !== null && prev > 0 ? value / prev : null,
    };
  });
}

/** The chart-ready series of a pivot run as chart data (percent when every measure is a share). */
export function pivotChartData(result: PivotResult): ChartData {
  const c = result.chart;
  const percent = result.kind === 'cohort' ? !!result.measures[0]?.percent : result.measures.length > 0 && result.measures.every((m) => m.percent);
  return { x: c.x.map(String), xKind: c.x_kind, series: c.series, truncatedSeries: c.truncated_series, percent };
}

/** What to draw for a run: a funnel, or a chart of `type` (default: the server's suggestion). */
export function chartKindOf(result: PivotResult, chosen: ChartType | null): ChartType | 'funnel' {
  if (result.kind === 'funnel') return 'funnel';
  if (result.kind === 'cohort') return 'line';
  if (chosen) return chosen;
  return isChartType(result.chart.suggested) ? result.chart.suggested : 'bar';
}

/** Whether a run can be drawn at all (some points and some series). */
export function hasChart(result: PivotResult): boolean {
  return result.chart.x.length > 0 && result.chart.series.length > 0;
}

interface SemanticColumn {
  key: string;
  label: string;
  role: 'dimension' | 'date' | 'measure';
}

/**
 * The chart that fits a semantic query result: one date dimension -> line, one category -> bar,
 * anything else (no dimension, several dimensions, no numbers) -> table only (null).
 */
export function semanticChart(res: { columns: SemanticColumn[]; rows: Array<Array<string | number | null>> }): { type: ChartType; data: ChartData } | null {
  const dims = res.columns.map((c, i) => ({ c, i })).filter((x) => x.c.role !== 'measure');
  const measures = res.columns.map((c, i) => ({ c, i })).filter((x) => x.c.role === 'measure');
  if (dims.length !== 1 || measures.length === 0 || res.rows.length === 0) return null;
  const dim = dims[0]!;
  const isDate = dim.c.role === 'date';
  const rows = isDate ? [...res.rows].sort((a, b) => String(a[dim.i]).localeCompare(String(b[dim.i]))) : res.rows;
  return {
    type: isDate ? 'line' : 'bar',
    data: {
      x: rows.map((r) => String(r[dim.i] ?? '')),
      xKind: isDate ? 'date' : 'category',
      series: measures.map((m) => ({
        name: m.c.label,
        values: rows.map((r) => (typeof r[m.i] === 'number' ? (r[m.i] as number) : null)),
      })),
    },
  };
}
