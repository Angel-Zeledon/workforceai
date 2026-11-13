import type { MetricCard } from '@/api/types';

/** Metrics where a smaller value wins; fallback when no MetricCard is known. */
export const ASCENDING_METRICS = new Set([
  'MAE',
  'MSE',
  'RMSE',
  'RMSLE',
  'MAPE',
  // Forecasting errors.
  'MASE',
  'RMSSE',
  'SMAPE',
]);

export interface ResultTrial {
  id: string;
  model_id: string;
  name: string | null;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  metrics: Record<string, number>;
  duration_ms: number | null;
  size_bytes: number | null;
  error: string | null;
  has_artifact: boolean;
  rank?: number | null;
  /** Baseline reference trial: never the "best" model nor a deploy candidate. */
  is_baseline?: boolean;
}

/**
 * True when a smaller value of `metric` is better. Prefers the engine's
 * MetricCard (`greater_is_better`), then the shared ascending-metric list.
 */
export function isLowerBetter(metric: string, cards?: MetricCard[]): boolean {
  const key = metric.toLowerCase();
  const card = (cards ?? []).find(
    (c) => c.id.toLowerCase() === key || c.name.toLowerCase() === key,
  );
  if (card) return !card.greater_is_better;
  return ASCENDING_METRICS.has(metric);
}

function hasMetric(t: ResultTrial, metric: string): boolean {
  return t.status === 'succeeded' && Number.isFinite(t.metrics[metric]);
}

/** Direction-aware ordering of trials by `metric`; trials without it go last. */
export function sortTrials(
  trials: ResultTrial[],
  metric: string,
  lowerBetter: boolean,
  descending?: boolean,
): ResultTrial[] {
  // `descending` is the displayed order; default = best first.
  const bestFirstDesc = !lowerBetter;
  const desc = descending ?? bestFirstDesc;
  return trials.slice().sort((a, b) => {
    const ha = hasMetric(a, metric);
    const hb = hasMetric(b, metric);
    if (ha !== hb) return ha ? -1 : 1;
    if (!ha) return 0;
    const d = a.metrics[metric] - b.metrics[metric];
    return desc ? -d : d;
  });
}

/** Best succeeded trial for `metric`, or null if none has it. */
export function pickBest(
  trials: ResultTrial[],
  metric: string,
  lowerBetter: boolean,
): ResultTrial | null {
  const first = sortTrials(trials, metric, lowerBetter)[0];
  return first && hasMetric(first, metric) ? first : null;
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  const rem = Math.round(s - m * 60);
  if (m < 60) return `${m}m ${rem}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export function formatBytes(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—';
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB'];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toFixed(v < 10 ? 2 : 1)} ${units[i]}`;
}

export function formatMetric(v: number | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—';
  if (v !== 0 && Math.abs(v) < 0.0001) return v.toExponential(2);
  if (Number.isInteger(v)) return String(v);
  return v.toFixed(4);
}

export interface RankingChoice {
  /** Metric the trials are ranked by; null when ranking by server `rank`. */
  metric: string | null;
  source: 'spec' | 'plan' | 'server-rank' | 'default' | 'first-key';
}

function matchKey(keys: string[], wanted: unknown): string | null {
  if (typeof wanted !== 'string' || !wanted) return null;
  const w = wanted.toLowerCase();
  return keys.find((k) => k.toLowerCase() === w) ?? null;
}

/**
 * Pick the ranking metric: (a) spec model_selection.sort or the run's
 * plan_params sort/optimize, (b) server-stamped trial rank, (c) engine default
 * (Accuracy / R2 / MASE), (d) first metric key.
 */
export function resolveRanking(opts: {
  keys: string[];
  trials: ResultTrial[];
  task?: string;
  specSort?: string | null;
  planParams?: Record<string, unknown> | null;
}): RankingChoice {
  const { keys, trials, task, specSort, planParams } = opts;
  const spec = matchKey(keys, specSort);
  if (spec) return { metric: spec, source: 'spec' };
  const plan = matchKey(keys, planParams?.sort) ?? matchKey(keys, planParams?.optimize);
  if (plan) return { metric: plan, source: 'plan' };
  if (trials.some((t) => t.status === 'succeeded' && t.rank != null))
    return { metric: null, source: 'server-rank' };
  const def = matchKey(
    keys,
    task === 'classification'
      ? 'Accuracy'
      : task === 'regression'
        ? 'R2'
        : task === 'time_series'
          ? 'MASE'
          : null,
  );
  if (def) return { metric: def, source: 'default' };
  return { metric: keys[0] ?? null, source: 'first-key' };
}

/** Succeeded trials by server rank (1 = best), everything else last. */
export function sortByServerRank(trials: ResultTrial[]): ResultTrial[] {
  const ok = (t: ResultTrial) => t.status === 'succeeded' && t.rank != null;
  return trials.slice().sort((a, b) => {
    if (ok(a) !== ok(b)) return ok(a) ? -1 : 1;
    return ok(a) ? (a.rank as number) - (b.rank as number) : 0;
  });
}
