import type { MetricCard } from '@/api/types';
import {
  EMPTY_VALUE,
  formatBytes as sharedFormatBytes,
  formatDuration as sharedFormatDuration,
  formatFixed,
  formatInteger,
  formatNumber,
} from '@/i18n/format';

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

/**
 * i18n key segment of an engine metric name ("Prec." -> "prec", "TT (Sec)" ->
 * "tt_sec"): i18next treats `.` and `:` in a key as separators.
 */
export function metricSlug(metric: string): string {
  return metric
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
}

export interface ResultTrial {
  id: string;
  model_id: string;
  name: string | null;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  metrics: Record<string, number>;
  duration_ms: number | null;
  size_bytes: number | null;
  error: string | null;
  error_code?: string | null;
  error_params?: Record<string, unknown> | null;
  /** Trial kind and ensemble record (blend / stack names are composed from them). */
  kind?: string | null;
  params?: Record<string, unknown> | null;
  parent_trial_ids?: string[] | null;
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

/** Locale-aware elapsed time (delegates to `@/i18n/format`). */
export const formatDuration = sharedFormatDuration;

/** Locale-aware binary size (delegates to `@/i18n/format`). */
export const formatBytes = sharedFormatBytes;

/** A metric value: 4 fixed decimals, integers as-is, tiny values in scientific notation. */
export function formatMetric(v: number | undefined): string {
  if (v == null || !Number.isFinite(v)) return EMPTY_VALUE;
  if (v !== 0 && Math.abs(v) < 0.0001)
    return formatNumber(v, { notation: 'scientific', maximumFractionDigits: 2 });
  if (Number.isInteger(v)) return formatInteger(v);
  return formatFixed(v, 4);
}

export interface RankingChoice {
  /** Metric the trials are ranked by; null when ranking by server `rank`. */
  metric: string | null;
  /** Metric the engine ranked by when the server stamped ranks (caption only). */
  engineMetric?: string | null;
  source: 'spec' | 'plan' | 'server-rank' | 'default' | 'first-key';
}

/** Engine default ranking metric per task (clustering ranks by Silhouette). */
export function engineDefaultMetric(task?: string): string | null {
  switch (task) {
    case 'classification':
      return 'Accuracy';
    case 'regression':
      return 'R2';
    case 'time_series':
      return 'MASE';
    case 'clustering':
      return 'Silhouette';
    default:
      return null;
  }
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
  const defName = engineDefaultMetric(task);
  const def = matchKey(keys, defName);
  if (trials.some((t) => t.status === 'succeeded' && t.rank != null))
    return { metric: null, engineMetric: def ?? defName, source: 'server-rank' };
  if (def) return { metric: def, source: 'default' };
  return { metric: keys[0] ?? null, source: 'first-key' };
}

/**
 * Metric an ensemble is compared on: the run's ranking metric when the
 * ensemble reports it, else the first numeric metric.
 */
export function ensembleMetricKey(opts: {
  ownMetrics: Record<string, number | string>;
  trials: ResultTrial[];
  task?: string;
  planParams?: Record<string, unknown> | null;
}): string | null {
  const keys = Object.entries(opts.ownMetrics)
    .filter(([, v]) => typeof v === 'number')
    .map(([k]) => k);
  if (keys.length === 0) return null;
  const r = resolveRanking({ keys, trials: opts.trials, task: opts.task, planParams: opts.planParams });
  const wanted = r.metric ?? matchKey(keys, r.engineMetric);
  return wanted ?? keys[0];
}

/** Succeeded trials by server rank (1 = best), everything else last. */
export function sortByServerRank(trials: ResultTrial[]): ResultTrial[] {
  const ok = (t: ResultTrial) => t.status === 'succeeded' && t.rank != null;
  return trials.slice().sort((a, b) => {
    if (ok(a) !== ok(b)) return ok(a) ? -1 : 1;
    return ok(a) ? (a.rank as number) - (b.rank as number) : 0;
  });
}
