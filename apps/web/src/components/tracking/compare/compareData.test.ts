import { describe, expect, it } from 'vitest';
import type { CompareData } from '@/api/trackingReports';
import { axisScale, axisValues, bestIndexes, buildAxes, defaultParallelColumns, runIdsOf, seriesFor } from './compareData';

const d: CompareData = {
  runs: [
    { id: 'r1', name: 'a', status: 'succeeded' },
    { id: 'r2', name: null, status: 'succeeded' },
  ],
  params: [
    { key: 'lr', values: ['0.1', '1e-3'], differs: true },
    { key: 'act', values: ['relu', 'relu'], differs: false },
  ],
  metrics: [
    { key: 'loss', values: [0.5, 0.2] },
    { key: 'system/cpu', values: [1, 2] },
  ],
  series: { loss: [[{ step: 0, value: 1, timestamp: 5000 }, { step: 1, value: 0.5, timestamp: 8000 }], []] },
};

describe('compare data helpers', () => {
  it('lists params then non-system metrics as axes with prefixed ids', () => {
    expect(buildAxes(d).map((a) => a.id)).toEqual(['params.lr', 'params.act', 'metrics.loss']);
  });

  it('reads numeric-looking params as numbers and others as text', () => {
    expect(axisValues(d, buildAxes(d)[0]!)).toEqual([0.1, 0.001]);
    expect(axisValues(d, buildAxes(d)[1]!)).toEqual(['relu', 'relu']);
  });

  it('picks the best of a row by the direction of the metric', () => {
    expect([...bestIndexes('loss', [0.5, 0.2, null])]).toEqual([1]);
    expect([...bestIndexes('accuracy', [0.5, 0.9])]).toEqual([1]);
    expect(bestIndexes('accuracy', [0.5, 0.5]).size).toBe(0);
    expect(bestIndexes('accuracy', [0.5, null]).size).toBe(0);
  });

  it('builds numeric and categorical scales', () => {
    const n = axisScale([1, 3, null]);
    expect([n.pos(1), n.pos(2), n.pos(3), n.pos(null)]).toEqual([0, 0.5, 1, null]);
    const c = axisScale(['b', 'a', 'b', null]);
    expect(c.categories).toEqual(['a', 'b']);
    expect([c.pos('a'), c.pos('b'), c.pos(null)]).toEqual([0, 1, null]);
    expect(axisScale([2, 2]).pos(2)).toBe(0.5);
  });

  it('starts parallel plots with the params that differ and the metrics', () => {
    expect(defaultParallelColumns(d)).toEqual(['params.lr', 'metrics.loss']);
  });

  it('turns series into seconds since the first point for the time axis', () => {
    expect(seriesFor(d, 'loss', 'time')[0]!.points.map((p) => p.step)).toEqual([0, 3]);
    expect(seriesFor(d, 'loss', 'step')[0]!.points.map((p) => p.step)).toEqual([0, 1]);
    expect(seriesFor(d, 'loss', 'step')[1]!.label).toBe('r2');
  });

  it('reads run ids from ?runs= and repeated run_id, without duplicates', () => {
    expect(runIdsOf(new URLSearchParams('runs=a,b,,a&run_id=c'))).toEqual(['a', 'b', 'c']);
  });
});
