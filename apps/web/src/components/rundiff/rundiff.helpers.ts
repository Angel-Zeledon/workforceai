/** Pure helpers of the run diff view. */

import { EMPTY_VALUE, formatDecimal, formatNumber } from '@/i18n/format';
import type { DiffArea, MetricDiff, MetricDirection, RunDiff } from '@/api/runInsights';

/** A value of a diff row as short text: numbers localised, objects as compact JSON. */
export function diffValue(v: unknown): string {
  if (v === null || v === undefined) return EMPTY_VALUE;
  if (typeof v === 'number') return formatNumber(v, { maximumFractionDigits: 6 });
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  if (typeof v === 'string') return v;
  try {
    return JSON.stringify(v);
  } catch {
    return String(v);
  }
}

/** `+0.0123` / `-0.0040`: a delta always carries its sign. */
export function signed(value: number, digits = 4): string {
  const text = formatDecimal(Math.abs(value), digits);
  if (value === 0) return text;
  return `${value > 0 ? '+' : '-'}${text}`;
}

export function directionTone(d: MetricDirection): 'success' | 'danger' | 'neutral' {
  return d === 'improved' ? 'success' : d === 'worsened' ? 'danger' : 'neutral';
}

export function metricOf(diff: RunDiff): Extract<MetricDiff, { available: true }> | null {
  return diff.metric.available ? diff.metric : null;
}

/** The areas that have something to show, in the order of the server's impact ranking, then the rest. */
export function visibleAreas(diff: RunDiff): DiffArea[] {
  const has: Record<DiffArea, boolean> = {
    dataset: diff.dataset.changed,
    features: diff.features.count > 0,
    hyperparameters: diff.hyperparameters.count > 0,
    config: diff.config.count > 0,
    seed: diff.seed.changed,
  };
  const ranked = diff.impact.map((i) => i.area).filter((a) => has[a]);
  const rest = (Object.keys(has) as DiffArea[]).filter((a) => has[a] && !ranked.includes(a));
  return [...ranked, ...rest];
}
