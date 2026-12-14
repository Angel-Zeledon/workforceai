import { describe, expect, it } from 'vitest';
import {
  areaPath,
  bandCenter,
  domainOf,
  funnelWidths,
  gaugeArc,
  gaugeFraction,
  lineSegments,
  scale,
  seriesData,
  stackLayers,
  tickIndexes,
} from '@/components/dashboards/charts/geometry';

describe('series data', () => {
  it('reads labels and every numeric series, nulls for non-numbers', () => {
    const d = seriesData({ columns: ['month', 'a', 'b'], series: ['a', 'b'], rows: [['Jan', 1, 'x'], ['Feb', 2, 3]] });
    expect(d.labels).toEqual(['Jan', 'Feb']);
    expect(d.series).toEqual([
      { name: 'a', values: [1, 2] },
      { name: 'b', values: [null, 3] },
    ]);
  });
});

describe('domains and scales', () => {
  it('always contains zero for bars and pads the data for lines', () => {
    expect(domainOf([5, 10], true)).toEqual({ lo: 0, hi: 10 });
    const d = domainOf([10, 20], false);
    expect(d.lo).toBeLessThan(10);
    expect(d.hi).toBeGreaterThan(20);
    expect(domainOf([], true)).toEqual({ lo: 0, hi: 1 });
    expect(domainOf([3, 3], false).hi).toBeGreaterThan(domainOf([3, 3], false).lo);
  });

  it('maps a value into a pixel range', () => {
    expect(scale(5, { lo: 0, hi: 10 }, 100, 0)).toBe(50);
  });

  it('places categories at the centre of their bands', () => {
    expect(bandCenter(0, 2, 0, 100)).toBe(25);
    expect(bandCenter(1, 2, 0, 100)).toBe(75);
  });

  it('breaks a line at a missing value', () => {
    expect(lineSegments([1, null, 2, 3], { lo: 0, hi: 3 }, 4)).toHaveLength(2);
  });

  it('closes an area path between a line and its baseline', () => {
    expect(areaPath([[0, 1], [10, 2]], [[0, 9], [10, 9]])).toBe('M 0.0,1.0 L 10.0,2.0 L 10.0,9.0 L 0.0,9.0 Z');
    expect(areaPath([], [])).toBe('');
  });
});

describe('stacking', () => {
  it('stacks positives up and negatives down', () => {
    const layers = stackLayers({ labels: ['x'], series: [{ name: 'a', values: [2] }, { name: 'b', values: [3] }, { name: 'c', values: [-1] }] });
    expect(layers[0]?.spans[0]).toEqual([0, 2]);
    expect(layers[1]?.spans[0]).toEqual([2, 5]);
    expect(layers[2]?.spans[0]).toEqual([-1, 0]);
  });
});

describe('ticks', () => {
  it('shows every label when few and at most six when many, always first and last', () => {
    expect(tickIndexes(3)).toEqual([0, 1, 2]);
    const t = tickIndexes(100);
    expect(t.length).toBeLessThanOrEqual(6);
    expect(t[0]).toBe(0);
    expect(t[t.length - 1]).toBe(99);
  });
});

describe('gauge', () => {
  it('clamps the fraction and handles a bad scale', () => {
    expect(gaugeFraction(50, 0, 100)).toBe(0.5);
    expect(gaugeFraction(500, 0, 100)).toBe(1);
    expect(gaugeFraction(-5, 0, 100)).toBe(0);
    expect(gaugeFraction('x', 0, 100)).toBe(0);
    expect(gaugeFraction(5, 10, 10)).toBe(0);
  });

  it('draws no arc at zero and a half-circle arc at the top', () => {
    expect(gaugeArc(0)).toBe('');
    expect(gaugeArc(1)).toBe('M 20 100 A 80 80 0 0 1 180.00 100.00');
  });
});

describe('funnel', () => {
  it('sizes steps against the largest, never below a sliver', () => {
    expect(funnelWidths([{ value: 100 }, { value: 50 }, { value: 0 }])).toEqual([1, 0.5, 0.02]);
  });
});
