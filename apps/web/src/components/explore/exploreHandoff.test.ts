import { describe, expect, it } from 'vitest';
import { buildSpec, initialState, stateFromSpec } from './exploreSpec';
import { handoffPath, parseHandoff } from './exploreHandoff';

describe('explore handoff', () => {
  it('reads the dataset and repeatable equality filters', () => {
    const h = parseHandoff(new URLSearchParams('dataset=ds1&filter=region:north&filter=hour:10:30'));
    expect(h.dataset).toBe('ds1');
    expect(h.filters.map((f) => [f.column, f.op, f.value])).toEqual([
      ['region', 'eq', 'north'],
      ['hour', 'eq', '10:30'],
    ]);
  });
  it('ignores filters without a column or a value', () => {
    const h = parseHandoff(new URLSearchParams('filter=novalue&filter=:x&filter=a:'));
    expect(h.filters).toEqual([]);
    expect(h.dataset).toBe('');
  });
  it('round-trips through the link builder', () => {
    const url = handoffPath('w1', 'ds1', [{ column: 'region', value: 'a&b' }]);
    const h = parseHandoff(new URL(url, 'http://x').searchParams);
    expect(h.filters[0]).toMatchObject({ column: 'region', value: 'a&b' });
  });
});

describe('chart type in the spec', () => {
  const cols = [{ name: 'region', kind: 'categorical' as const, distinct: 3 }];
  it('is written for pivots and read back', () => {
    const s = { ...initialState(), rows: [{ column: 'region', shape: 'none' as const, unit: '', bins: 10, topN: '', other: true }], chartType: 'stacked_bar' as const };
    const spec = buildSpec(s, cols);
    expect(spec.chart).toEqual({ type: 'stacked_bar' });
    expect(stateFromSpec(spec).chartType).toBe('stacked_bar');
  });
  it('is left out when not chosen, and never sent for cohorts or funnels', () => {
    expect(buildSpec(initialState(), cols).chart).toBeUndefined();
    const cohort = { ...initialState(), kind: 'cohort' as const, entity: 'region', date: 'region', chartType: 'bar' as const };
    expect(buildSpec(cohort, cols).chart).toBeUndefined();
    expect(stateFromSpec({ kind: 'cohort', entity: 'a', date: 'd', chart: { type: 'bar' } }).chartType).toBe('');
  });
});
