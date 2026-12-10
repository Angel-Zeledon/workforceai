/** Pure helpers for the compare views and report blocks (no React). */
import type { TrackingPoint } from '@/api/types';
import type { CompareData } from '@/api/trackingReports';
import type { ChartSeries } from '@/components/tracking/chartMath';

export type Cell = string | number | null;

/** A param or a metric a chart can use as an axis; `id` is `params.<key>` or `metrics.<key>`. */
export interface Axis {
  id: string;
  kind: 'param' | 'metric';
  key: string;
}

export const isSystemKey = (key: string) => key.startsWith('system/');

export function runLabel(d: Pick<CompareData, 'runs'>, i: number): string {
  const r = d.runs[i];
  return r?.name || r?.id.slice(0, 8) || '';
}

export function parseAxisId(id: string): Axis | null {
  const m = /^(params|metrics)\.(.+)$/.exec(id);
  if (!m) return null;
  return { id, kind: m[1] === 'params' ? 'param' : 'metric', key: m[2]! };
}

/** Every param, then every non-system metric, in the order the server sent them. */
export function buildAxes(d: CompareData): Axis[] {
  return [
    ...d.params.map((p) => ({ id: `params.${p.key}`, kind: 'param' as const, key: p.key })),
    ...d.metrics
      .filter((m) => !isSystemKey(m.key))
      .map((m) => ({ id: `metrics.${m.key}`, kind: 'metric' as const, key: m.key })),
  ];
}

const NUMERIC = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

/** Params are strings; a param whose every value is a number is treated as numeric. */
export function axisValues(d: CompareData, axis: Axis): Cell[] {
  if (axis.kind === 'metric') return d.metrics.find((m) => m.key === axis.key)?.values ?? d.runs.map(() => null);
  const raw = d.params.find((p) => p.key === axis.key)?.values ?? d.runs.map(() => null);
  const present = raw.filter((v): v is string => v !== null && v !== '');
  if (present.length > 0 && present.every((v) => NUMERIC.test(v.trim()))) {
    return raw.map((v) => (v === null || v === '' ? null : Number(v)));
  }
  return raw;
}

/** Axes a parallel plot starts with: params that differ first, then metrics, at most `max`. */
export function defaultParallelColumns(d: CompareData, max = 6): string[] {
  const differing = d.params.filter((p) => p.differs).map((p) => `params.${p.key}`);
  const metrics = d.metrics.filter((m) => !isSystemKey(m.key)).map((m) => `metrics.${m.key}`);
  return [...differing.slice(0, Math.max(1, max - Math.min(metrics.length, 2))), ...metrics].slice(0, max);
}

/** Metrics where a smaller value wins; everything else is "higher is better". */
const LOWER_BETTER = /(loss|error|err$|mse|rmse|mae|mape|logloss|perplexity|wer|cer|distance|latency|time)/i;
export const isLowerBetter = (key: string) => LOWER_BETTER.test(key);

/** Indexes holding the best value of a metric row (none when all runs tie or fewer than 2 have it). */
export function bestIndexes(key: string, values: readonly (number | null)[]): Set<number> {
  const present = values.map((v, i) => [v, i] as const).filter((p): p is readonly [number, number] => p[0] !== null);
  if (present.length < 2) return new Set();
  const nums = present.map((p) => p[0]);
  const target = isLowerBetter(key) ? Math.min(...nums) : Math.max(...nums);
  if (nums.every((v) => v === target)) return new Set();
  return new Set(present.filter((p) => p[0] === target).map((p) => p[1]));
}

/**
 * One chart series per run for a metric. For `x = "time"` the step becomes
 * the seconds since the run's first point (so runs started at different times
 * line up); smoothing and log scale are done by the chart.
 */
export function seriesFor(d: CompareData, metric: string, x: 'step' | 'time'): ChartSeries[] {
  const perRun = d.series[metric] ?? [];
  return d.runs.map((_, i) => {
    const pts: TrackingPoint[] = perRun[i] ?? [];
    const t0 = pts[0]?.timestamp ?? 0;
    return {
      label: runLabel(d, i),
      points: pts.map((p) => ({ step: x === 'time' ? Math.round((p.timestamp - t0) / 1000) : p.step, value: p.value })),
    };
  });
}

export interface Scale {
  kind: 'numeric' | 'categorical';
  min: number;
  max: number;
  /** Categorical: the distinct values in axis order. */
  categories: string[];
  /** Position of a value on the axis in [0, 1]; null when the value is missing. */
  pos: (v: Cell) => number | null;
}

/** Scale of one axis: linear for numbers, evenly spaced for categories. */
export function axisScale(values: readonly Cell[]): Scale {
  const present = values.filter((v): v is string | number => v !== null);
  if (present.length > 0 && present.every((v) => typeof v === 'number' && Number.isFinite(v))) {
    const nums = present as number[];
    const min = Math.min(...nums);
    const max = Math.max(...nums);
    return {
      kind: 'numeric',
      min,
      max,
      categories: [],
      pos: (v) => (typeof v !== 'number' ? null : max === min ? 0.5 : (v - min) / (max - min)),
    };
  }
  const categories = [...new Set(present.map(String))].sort((a, b) => a.localeCompare(b));
  const n = categories.length;
  return {
    kind: 'categorical',
    min: 0,
    max: Math.max(0, n - 1),
    categories,
    pos: (v) => {
      if (v === null) return null;
      const i = categories.indexOf(String(v));
      return i < 0 ? null : n === 1 ? 0.5 : i / (n - 1);
    },
  };
}

/** Run ids of `?runs=a,b` (a repeated `run_id` is accepted too), without duplicates. */
export function runIdsOf(search: URLSearchParams): string[] {
  const raw = [...(search.get('runs') ?? '').split(','), ...search.getAll('run_id')];
  return [...new Set(raw.map((s) => s.trim()).filter(Boolean))];
}
