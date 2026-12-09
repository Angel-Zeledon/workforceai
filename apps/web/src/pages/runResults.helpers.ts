import type { MetricCard, TrialRecipe } from '@/api/types';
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
  /** Repairs and cautions the worker recorded while training. */
  notes?: { code: string; params: Record<string, unknown> }[];
  parent_trial_ids?: string[] | null;
  has_artifact: boolean;
  rank?: number | null;
  /** Baseline reference trial: never the "best" model nor a deploy candidate. */
  is_baseline?: boolean;
  /** The transformations this model trained with. */
  recipe?: TrialRecipe | null;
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

/** A metric value: 4 fixed decimals (2 from 100 up), integers as-is, tiny values in scientific notation. */
export function formatMetric(v: number | undefined): string {
  if (v == null || !Number.isFinite(v)) return EMPTY_VALUE;
  if (v !== 0 && Math.abs(v) < 0.0001)
    return formatNumber(v, { notation: 'scientific', maximumFractionDigits: 2 });
  if (Number.isInteger(v)) return formatInteger(v);
  // Large values (errors in the thousands) need no more than cents.
  return formatFixed(v, Math.abs(v) >= 100 ? 2 : 4);
}

/** From here up a card shows the compact form ("1,27 M"); the exact value goes in a tooltip. */
const COMPACT_FROM = 1_000_000;

/**
 * A metric for a card or other tight spot: the table rule of `formatMetric`, but
 * very large values (squared errors in the millions) are compacted so they fit.
 * `title` is the exact value, set only when the text was shortened.
 */
export function formatMetricCompact(v: number | undefined): { text: string; title?: string } {
  if (v == null || !Number.isFinite(v)) return { text: EMPTY_VALUE };
  if (Math.abs(v) >= COMPACT_FROM)
    return {
      text: formatNumber(v, { notation: 'compact', maximumFractionDigits: 2 }),
      title: formatNumber(v, { maximumFractionDigits: 2 }),
    };
  return { text: formatMetric(v) };
}

export interface RankingChoice {
  /** Metric the trials are ranked by; null when ranking by server `rank`. */
  metric: string | null;
  /** Metric the engine ranked by when the server stamped ranks (caption only). */
  engineMetric?: string | null;
  source: 'spec' | 'plan' | 'server-rank' | 'default' | 'first-key';
}

/**
 * Legacy metrics order (servers without `ranked_by`; `_sort_key` in the run
 * orchestrator): first present of these wins, per row. It ignored the task
 * and any plan sort, so the caption may only name one of these.
 */
/** Measured only when one of two classes is under 10% of the rows; ranks those runs. */
export const PR_AUC = 'PR-AUC';

const SERVER_RANK_ORDER = ['Accuracy', 'AUC', 'F1', 'R2', 'MAE', 'RMSE', 'MSE'];

function serverRankMetric(keys: string[]): string | null {
  for (const k of SERVER_RANK_ORDER) {
    const m = matchKey(keys, k);
    if (m) return m;
  }
  return null;
}

function matchKey(keys: string[], wanted: unknown): string | null {
  if (typeof wanted !== 'string' || !wanted) return null;
  const w = wanted.toLowerCase();
  return keys.find((k) => k.toLowerCase() === w) ?? null;
}

/**
 * Pick the ranking metric: (a) server-stamped trial rank (caption names the
 * first of Accuracy, AUC, F1, R2, MAE, RMSE, MSE present, as the server does),
 * (b) spec model_selection.sort or plan_params sort/optimize, (c) client
 * default (AUC, else Accuracy / R2 / MASE), (d) first metric key.
 */
export function resolveRanking(opts: {
  keys: string[];
  trials: ResultTrial[];
  task?: string;
  specSort?: string | null;
  planParams?: Record<string, unknown> | null;
  /** `ranked_by` of the run response; absent / null on older servers or runs. */
  rankedBy?: string | null;
}): RankingChoice {
  const { keys, trials, task, specSort, planParams, rankedBy } = opts;
  // Server-stamped ranks win: the server ignores spec / plan sort, so naming
  // them would claim a metric it did not use. Name only what it really used.
  if (trials.some((t) => t.status === 'succeeded' && t.rank != null))
    return {
      metric: null,
      // The server says what it ranked by; older servers fall back to its legacy order.
      engineMetric: matchKey(keys, rankedBy) ?? (rankedBy ? null : serverRankMetric(keys)),
      source: 'server-rank',
    };
  const spec = matchKey(keys, specSort);
  if (spec) return { metric: spec, source: 'spec' };
  const plan = matchKey(keys, planParams?.sort) ?? matchKey(keys, planParams?.optimize);
  if (plan) return { metric: plan, source: 'plan' };
  // No server ranks yet: the leaderboard is sorted client-side by the task default.
  // Classification, as the server: PR-AUC (reported only when one of two classes
  // is rare), else AUC, else Accuracy.
  const has = (name: string) => keys.some((k) => k.toLowerCase() === name.toLowerCase());
  const def = matchKey(
    keys,
    task === 'classification'
      ? has(PR_AUC)
        ? PR_AUC
        : has('AUC')
          ? 'AUC'
          : 'Accuracy'
      : task === 'regression'
        ? 'R2'
        : task === 'time_series'
          ? 'MASE'
          : null,
  );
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
