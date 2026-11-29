import { describe, expect, it } from 'vitest';
import { MAX_CHART_REQUESTS, chartRequestsRunning, queueChartRequest } from './chartQueue';
import { chartKindsFor, resolveChartKind } from './chartKinds';

describe('queueChartRequest', () => {
  it('never runs more than the cap at once and finishes everything', async () => {
    let peak = 0;
    let active = 0;
    const job = async () => {
      active += 1;
      peak = Math.max(peak, active);
      await new Promise((r) => setTimeout(r, 5));
      active -= 1;
      return 1;
    };
    const out = await Promise.all(Array.from({ length: 12 }, () => queueChartRequest(job)));
    expect(out).toHaveLength(12);
    expect(peak).toBe(MAX_CHART_REQUESTS);
    expect(chartRequestsRunning()).toBe(0);
  });

  it('frees its slot when a request fails', async () => {
    await expect(queueChartRequest(() => Promise.reject(new Error('x')))).rejects.toThrow('x');
    expect(chartRequestsRunning()).toBe(0);
  });
});

describe('chart kinds', () => {
  it('offers per-model kinds for every task and none for an unknown one', () => {
    for (const task of ['classification', 'regression', 'time_series', 'anomaly', 'clustering'])
      expect(chartKindsFor(task).length).toBeGreaterThan(0);
    expect(chartKindsFor('nope')).toEqual([]);
    expect(chartKindsFor(undefined)).toEqual([]);
  });
  it('leaves out charts that are the same for every model or refit it', () => {
    const all = ['classification', 'regression', 'clustering', 'time_series'].flatMap(chartKindsFor);
    for (const k of ['class_distribution', 'learning_curve', 'elbow_curve', 'acf', 'decomposition'])
      expect(all).not.toContain(k);
  });
  it('falls back to the first kind of the task', () => {
    expect(resolveChartKind('regression', 'roc_curve')).toBe('prediction_error');
    expect(resolveChartKind('classification', 'pr_curve')).toBe('pr_curve');
    expect(resolveChartKind('nope', 'x')).toBeNull();
  });
});
