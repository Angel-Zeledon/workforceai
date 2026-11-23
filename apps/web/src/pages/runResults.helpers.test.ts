import { describe, expect, it } from 'vitest';
import type { MetricCard } from '@/api/types';
import {
  formatBytes,
  formatDuration,
  formatMetric,
  isLowerBetter,
  pickBest,
  resolveRanking,
  ensembleMetricKey,
  sortTrials,
  type ResultTrial,
} from './runResults.helpers';

const mk = (id: string, m: Record<string, number>, over: Partial<ResultTrial> = {}): ResultTrial => ({
  id,
  model_id: id,
  name: id,
  status: 'succeeded',
  metrics: m,
  duration_ms: 1000,
  size_bytes: 2048,
  error: null,
  has_artifact: true,
  ...over,
});

describe('metric direction', () => {
  it('RMSE ascending, Accuracy descending', () => {
    const t = [mk('a', { RMSE: 3, Accuracy: 0.8 }), mk('b', { RMSE: 1, Accuracy: 0.9 })];
    expect(pickBest(t, 'RMSE', isLowerBetter('RMSE'))?.id).toBe('b');
    expect(pickBest(t, 'Accuracy', isLowerBetter('Accuracy'))?.id).toBe('b');
    expect(sortTrials(t, 'RMSE', true).map((x) => x.id)).toEqual(['b', 'a']);
    expect(sortTrials(t, 'Accuracy', false).map((x) => x.id)).toEqual(['b', 'a']);
  });
  it('TT (Sec) is not a quality metric', () => {
    expect(isLowerBetter('TT (Sec)')).toBe(false);
  });
  it('MetricCard overrides the fallback list', () => {
    const cards = [{ id: 'custom', name: 'Custom', greater_is_better: false }] as MetricCard[];
    expect(isLowerBetter('Custom', cards)).toBe(true);
    expect(isLowerBetter('Accuracy', cards)).toBe(false);
  });
  it('failed trials never win and sort last', () => {
    const t = [mk('f', { RMSE: 0 }, { status: 'failed' }), mk('ok', { RMSE: 5 })];
    expect(pickBest(t, 'RMSE', true)?.id).toBe('ok');
    expect(sortTrials(t, 'RMSE', true).map((x) => x.id)).toEqual(['ok', 'f']);
  });
  it('returns null when nothing qualifies', () => {
    expect(pickBest([mk('f', {}, { status: 'failed' })], 'RMSE', true)).toBeNull();
  });
});

describe('formatting', () => {
  it('durations', () => {
    expect(formatDuration(null)).toBe('—');
    expect(formatDuration(420)).toBe('420 ms');
    expect(formatDuration(12_340)).toBe('12.3 s');
    expect(formatDuration(125_000)).toBe('2m 05s');
  });
  it('bytes', () => {
    expect(formatBytes(null)).toBe('—');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.00 KB');
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.00 MB');
  });
  it('metrics', () => {
    expect(formatMetric(0.912345)).toBe('0.9123');
    expect(formatMetric(undefined)).toBe('—');
  });
});

describe('metricSlug', () => {
  it('turns engine metric names into safe i18n key segments', async () => {
    const { metricSlug } = await import('./runResults.helpers');
    expect(metricSlug('Prec.')).toBe('prec');
    expect(metricSlug('TT (Sec)')).toBe('tt_sec');
    expect(metricSlug('R2')).toBe('r2');
  });
});

describe('resolveRanking caption metric', () => {
  const ranked = [mk('a', { Accuracy: 0.8 }, { rank: 1 })];
  it.each([
    ['classification', 'Accuracy'],
    ['regression', 'R2'],
    ['time_series', 'MASE'],
    ['clustering', 'Silhouette'],
  ])('server-ranked %s run names %s', (task, metric) => {
    const r = resolveRanking({ keys: ['Foo'], trials: ranked, task });
    expect(r.source).toBe('server-rank');
    expect(r.metric).toBeNull();
    expect(r.engineMetric).toBe(metric);
  });
  it('anomaly has no engine metric', () => {
    expect(resolveRanking({ keys: [], trials: ranked, task: 'anomaly' }).engineMetric).toBeNull();
  });
});

describe('ensembleMetricKey', () => {
  it('uses the engine default for a server-ranked regression run', () => {
    const trials = [mk('a', { MAE: 1, R2: 0.9 }, { rank: 1 })];
    expect(
      ensembleMetricKey({ ownMetrics: { MAE: 1, R2: 0.9 }, trials, task: 'regression' }),
    ).toBe('R2');
  });
  it('prefers plan sort, falls back to first numeric', () => {
    expect(
      ensembleMetricKey({ ownMetrics: { MAE: 1, R2: 0.9 }, trials: [], planParams: { sort: 'MAE' } }),
    ).toBe('MAE');
    expect(ensembleMetricKey({ ownMetrics: { x: 'a', MAE: 1 }, trials: [] })).toBe('MAE');
  });
});
