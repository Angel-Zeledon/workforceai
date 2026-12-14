import { describe, expect, it } from 'vitest';
import type { SweepDetail, SweepPoint } from '@/api/science';
import { estimatePoints, sweepChart } from './sweepMath';

const base = { id: 's', name: 'n', tool: 't', status: 'succeeded', backend: 'local', total: 0, done: 0, failed: 0, base_params: {}, output_metric: 'm', created_by: null, created_at: '', finished_at: null } as const;
const pt = (i: number, params: Record<string, number>, m: number | null): SweepPoint => ({ index: i, params, status: m === null ? ('failed' as const) : ('succeeded' as const), metrics: m === null ? {} : { m: m }, error: null });

describe('estimatePoints', () => {
  it('multiplies grid axes and uses samples for the other methods', () => {
    const axes = [
      { param: 'a', mode: 'values' as const, values: [1, 2, 3] },
      { param: 'b', mode: 'log' as const, start: 1, stop: 100, count: 5 },
    ];
    expect(estimatePoints('grid', axes, 50)).toBe(15);
    expect(estimatePoints('sobol', axes, 50)).toBe(50);
    expect(estimatePoints('grid', [], 50)).toBe(0);
  });
});

describe('sweepChart', () => {
  it('one axis: a line of the metric against the param, sorted, failures left out', () => {
    const s: SweepDetail = { ...base, method: 'grid', axes: [{ param: 'k', mode: 'log', start: 1, stop: 10, count: 3 }], points: [pt(2, { k: 10 }, 3), pt(0, { k: 1 }, 1), pt(1, { k: 3 }, null)] };
    const c = sweepChart(s, 'm');
    expect(c?.kind).toBe('plot');
    if (c?.kind === 'plot') {
      expect(c.block.series[0]).toMatchObject({ kind: 'line', x: [1, 10], y: [1, 3] });
      expect(c.block.x_log).toBe(true);
    }
  });
  it('two grid axes: a heatmap', () => {
    const s: SweepDetail = {
      ...base,
      method: 'grid',
      axes: [
        { param: 'a', mode: 'values', values: [1, 2] },
        { param: 'b', mode: 'values', values: [10, 20] },
      ],
      points: [pt(0, { a: 1, b: 10 }, 1), pt(1, { a: 2, b: 10 }, 2), pt(2, { a: 1, b: 20 }, 3), pt(3, { a: 2, b: 20 }, 4)],
    };
    const c = sweepChart(s, 'm');
    expect(c?.kind).toBe('heatmap');
    if (c?.kind === 'heatmap') expect(c.block.z).toEqual([[1, 2], [3, 4]]);
  });
  it('no metric or no finished point: nothing', () => {
    expect(sweepChart({ ...base, method: 'grid', axes: [], points: [] }, 'm')).toBeNull();
    expect(sweepChart({ ...base, method: 'grid', axes: [{ param: 'a', mode: 'values', values: [1] }], points: [pt(0, { a: 1 }, null)] }, 'm')).toBeNull();
  });
});
