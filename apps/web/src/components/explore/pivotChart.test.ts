import { describe, expect, it } from 'vitest';
import type { PivotResult } from '@/api/pivot';
import {
  areaPath,
  chartKindOf,
  clipPoints,
  funnelSteps,
  hasChart,
  labelIndices,
  lineSegments,
  niceScale,
  pivotChartData,
  semanticChart,
  stackLayout,
  valueRange,
  type ChartData,
} from './pivotChart';

const result = (over: Partial<PivotResult> & { suggested?: string } = {}): PivotResult =>
  ({
    kind: 'pivot',
    measures: [{ alias: 'n', fn: 'count', percent: false, value: 'number' }],
    chart: { x: ['a', 'b'], x_kind: 'category', series: [{ name: 'n', values: [1, 2] }], suggested: over.suggested ?? 'bar', truncated_series: false },
    ...over,
  }) as unknown as PivotResult;

describe('niceScale', () => {
  it('starts at zero and ends on a round tick', () => {
    const s = niceScale(0, 87);
    expect(s.min).toBe(0);
    expect(s.max).toBeGreaterThanOrEqual(87);
    expect(s.ticks[0]).toBe(0);
    expect(s.ticks.every((t, i) => i === 0 || t > s.ticks[i - 1]!)).toBe(true);
  });
  it('covers negatives and survives an empty range', () => {
    expect(niceScale(-30, 10).min).toBeLessThanOrEqual(-30);
    const flat = niceScale(0, 0);
    expect(flat.max).toBeGreaterThan(flat.min);
    expect(niceScale(Number.NaN, 5).ticks.length).toBeGreaterThan(1);
  });
});

describe('stacking and ranges', () => {
  const series = [
    { name: 'a', values: [2, -1, null] },
    { name: 'b', values: [3, -2, 4] },
  ];
  it('stacks positives up and negatives down from zero', () => {
    const l = stackLayout(series, 3);
    expect(l[0]![0]).toEqual({ y0: 0, y1: 2 });
    expect(l[1]![0]).toEqual({ y0: 2, y1: 5 });
    expect(l[0]![1]).toEqual({ y0: 0, y1: -1 });
    expect(l[1]![1]).toEqual({ y0: -1, y1: -3 });
    expect(l[0]![2]).toEqual({ y0: 0, y1: 0 });
  });
  it('ranges use stack totals only when stacked', () => {
    expect(valueRange(series, 3, true)).toEqual({ lo: -3, hi: 5 });
    expect(valueRange(series, 3, false)).toEqual({ lo: -2, hi: 4 });
  });
});

describe('labels and paths', () => {
  it('prints every label when few, a spread when many', () => {
    expect(labelIndices(5).size).toBe(5);
    const many = labelIndices(100, 10);
    expect(many.size).toBeLessThanOrEqual(10);
    expect(many.has(0)).toBe(true);
  });
  it('breaks a line at a missing value', () => {
    const segs = lineSegments([1, 2, null, 3, 4], (i) => i * 10, (v) => 100 - v);
    expect(segs).toHaveLength(2);
    expect(segs[0]).toBe('M0 99 L10 98');
  });
  it('fills only runs of two or more points', () => {
    const a = areaPath([1, null, 2, 3], (i) => i * 10, (v) => 100 - v, 100);
    expect(a).toHaveLength(1);
    expect(a[0]!.endsWith('Z')).toBe(true);
  });
  it('clips bars sooner than lines', () => {
    const data: ChartData = { x: Array.from({ length: 100 }, (_, i) => String(i)), xKind: 'category', series: [{ name: 's', values: Array(100).fill(1) }] };
    expect(clipPoints(data, 'bar').data.x).toHaveLength(60);
    expect(clipPoints(data, 'bar').clipped).toBe(40);
    expect(clipPoints(data, 'line').clipped).toBe(0);
  });
});

describe('funnel and kinds', () => {
  it('works out the share of the first and of the previous step', () => {
    const steps = funnelSteps({ x: ['visit', 'cart', 'buy'], xKind: 'category', series: [{ name: 'entities', values: [200, 100, 25] }] });
    expect(steps.map((s) => s.pctFirst)).toEqual([1, 0.5, 0.125]);
    expect(steps.map((s) => s.pctPrev)).toEqual([null, 0.5, 0.25]);
  });
  it('has no share when the first step is empty', () => {
    expect(funnelSteps({ x: ['a', 'b'], xKind: 'category', series: [{ name: 'e', values: [0, 0] }] })[1]!.pctFirst).toBeNull();
  });
  it('picks the chart: funnel and cohort are fixed, otherwise choice then suggestion', () => {
    expect(chartKindOf(result({ kind: 'funnel' }), 'bar')).toBe('funnel');
    expect(chartKindOf(result({ kind: 'cohort' }), 'bar')).toBe('line');
    expect(chartKindOf(result({ suggested: 'area' }), null)).toBe('area');
    expect(chartKindOf(result({ suggested: 'area' }), 'stacked_bar')).toBe('stacked_bar');
    expect(chartKindOf(result({ suggested: 'weird' }), null)).toBe('bar');
  });
  it('knows when there is nothing to draw and when values are shares', () => {
    expect(hasChart(result())).toBe(true);
    expect(hasChart(result({ chart: { x: [], x_kind: 'category', series: [], suggested: 'bar', truncated_series: false } }))).toBe(false);
    expect(pivotChartData(result({ measures: [{ alias: 'n', fn: 'count', percent: true, value: 'number' }] })).percent).toBe(true);
  });
});

describe('semanticChart', () => {
  const cols = (dimRole: 'date' | 'dimension') => [
    { key: 'd', label: 'D', role: dimRole },
    { key: 'm', label: 'Revenue', role: 'measure' as const },
  ];
  it('draws a line for one date and sorts it', () => {
    const c = semanticChart({ columns: cols('date'), rows: [['2025-02', 5], ['2025-01', 3]] });
    expect(c?.type).toBe('line');
    expect(c?.data.x).toEqual(['2025-01', '2025-02']);
    expect(c?.data.series[0]!.values).toEqual([3, 5]);
  });
  it('draws bars for one category', () => {
    expect(semanticChart({ columns: cols('dimension'), rows: [['north', 5]] })?.type).toBe('bar');
  });
  it('is table only without a dimension, with two, or without rows', () => {
    expect(semanticChart({ columns: [{ key: 'm', label: 'M', role: 'measure' }], rows: [[1]] })).toBeNull();
    expect(
      semanticChart({ columns: [{ key: 'a', label: 'A', role: 'dimension' }, { key: 'b', label: 'B', role: 'date' }, { key: 'm', label: 'M', role: 'measure' }], rows: [['x', '2025', 1]] }),
    ).toBeNull();
    expect(semanticChart({ columns: cols('dimension'), rows: [] })).toBeNull();
  });
});
