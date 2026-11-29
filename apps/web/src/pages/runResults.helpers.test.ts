import { describe, expect, it } from 'vitest';
import type { MetricCard } from '@/api/types';
import {
  formatBytes,
  formatDuration,
  formatMetric,
  formatMetricCompact,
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
    expect(formatMetric(5837.6312)).toBe('5,837.63');
    expect(formatMetric(99.98765)).toBe('99.9877');
    expect(formatMetric(-1234.5678)).toBe('-1,234.57');
  });
  it('card metrics: table rule, huge values compact with the exact one as title', () => {
    expect(formatMetricCompact(23521.2306)).toEqual({ text: '23,521.23' });
    expect(formatMetricCompact(undefined)).toEqual({ text: '—' });
    expect(formatMetricCompact(1_271_676_945.123)).toEqual({
      text: '1.27B',
      title: '1,271,676,945.12',
    });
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

describe('resolveRanking caption metric (mirrors the server sort order)', () => {
  const rk = (m: Record<string, number>) => [mk('a', m, { rank: 1 })];
  const caption = (m: Record<string, number>, extra = {}) =>
    resolveRanking({ keys: Object.keys(m), trials: rk(m), ...extra }).engineMetric;
  it('classification: Accuracy first, then AUC, F1', () => {
    expect(caption({ AUC: 0.9, Accuracy: 0.8, F1: 0.7 })).toBe('Accuracy');
    expect(caption({ F1: 0.7, AUC: 0.9 })).toBe('AUC');
    expect(caption({ F1: 0.7, Recall: 0.5 })).toBe('F1');
  });
  it('regression: R2, else MAE, RMSE, MSE', () => {
    expect(caption({ MAE: 1, R2: 0.9 })).toBe('R2');
    expect(caption({ RMSE: 2, MAE: 1 })).toBe('MAE');
    expect(caption({ MSE: 4, RMSE: 2 })).toBe('RMSE');
  });
  it('time series names R2 only when present, never MASE', () => {
    expect(caption({ MASE: 1, RMSSE: 1, R2: 0.5 }, { task: 'time_series' })).toBe('R2');
    expect(caption({ MASE: 1, RMSSE: 1, MAE: 3 }, { task: 'time_series' })).toBe('MAE');
  });
  it('clustering / anomaly metrics outside the server list name nothing', () => {
    expect(caption({ Silhouette: 0.4, 'Calinski-Harabasz': 10 }, { task: 'clustering' })).toBeNull();
    expect(caption({ Score: 1 }, { task: 'anomaly' })).toBeNull();
  });
  it('a plan sort is not claimed when the server ranked', () => {
    const r = resolveRanking({
      keys: ['Accuracy', 'F1'],
      trials: rk({ Accuracy: 0.9, F1: 0.8 }),
      planParams: { sort: 'F1' },
    });
    expect(r.source).toBe('server-rank');
    expect(r.metric).toBeNull();
    expect(r.engineMetric).toBe('Accuracy');
  });
});

describe('resolveRanking with ranked_by from the server', () => {
  const rk = (m: Record<string, number>) => [mk('a', m, { rank: 1 })];
  it('names the metric the server reports, even for clustering', () => {
    const m = { Silhouette: 0.4, 'Calinski-Harabasz': 10 };
    const r = resolveRanking({ keys: Object.keys(m), trials: rk(m), rankedBy: 'Silhouette' });
    expect(r.engineMetric).toBe('Silhouette');
  });
  it('names nothing when the reported metric is not a column', () => {
    const r = resolveRanking({ keys: ['Accuracy'], trials: rk({ Accuracy: 1 }), rankedBy: 'Nope' });
    expect(r.engineMetric).toBeNull();
  });
  it('null falls back to the legacy order', () => {
    const r = resolveRanking({ keys: ['AUC'], trials: rk({ AUC: 1 }), rankedBy: null });
    expect(r.engineMetric).toBe('AUC');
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
