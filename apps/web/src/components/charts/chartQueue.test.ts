import { describe, expect, it } from 'vitest';
import {
  MAX_BUSY_RETRIES,
  MAX_CHART_REQUESTS,
  backoffDelayMs,
  chartRequestsRunning,
  fetchChart,
  queueChartRequest,
} from './chartQueue';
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

describe('fetchChart', () => {
  const busy = () => Object.assign(new Error('busy'), { response: { status: 503 } });

  it('retries a busy renderer after a back-off and then succeeds', async () => {
    const waits: number[] = [];
    let calls = 0;
    const out = await fetchChart(
      async () => {
        calls += 1;
        if (calls < 3) throw busy();
        return 'ok';
      },
      async (ms) => {
        waits.push(ms);
      },
    );
    expect(out).toBe('ok');
    expect(waits).toHaveLength(2);
    expect(waits[1]!).toBeGreaterThan(0);
    expect(chartRequestsRunning()).toBe(0);
  });

  it('does not retry other errors, and gives up after the retry budget', async () => {
    let calls = 0;
    await expect(
      fetchChart(async () => {
        calls += 1;
        throw Object.assign(new Error('x'), { response: { status: 400 } });
      }),
    ).rejects.toThrow('x');
    expect(calls).toBe(1);
    calls = 0;
    await expect(
      fetchChart(
        async () => {
          calls += 1;
          throw busy();
        },
        async () => {},
      ),
    ).rejects.toThrow('busy');
    expect(calls).toBe(MAX_BUSY_RETRIES + 1);
  });

  it('jitters and grows the delay', () => {
    expect(backoffDelayMs(0, () => 0)).toBe(500);
    expect(backoffDelayMs(0, () => 1)).toBe(1500);
    expect(backoffDelayMs(2, () => 0.5)).toBe(4000);
    expect(backoffDelayMs(9, () => 0.5)).toBe(8000);
  });
});
