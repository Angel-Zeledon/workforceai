import { describe, expect, it } from 'vitest';
import type { PivotColumn } from '@/api/pivot';
import {
  buildSpec,
  emptyDim,
  emptyFilter,
  emptyMeasure,
  filterSpec,
  initialState,
  missingPiece,
  stateFromSpec,
} from './exploreSpec';

const columns: PivotColumn[] = [
  { name: 'region', kind: 'categorical', distinct: 4 },
  { name: 'units', kind: 'numeric', distinct: 7 },
  { name: 'revenue', kind: 'numeric', distinct: 50 },
  { name: 'date', kind: 'datetime', distinct: 120 },
  { name: 'customer', kind: 'categorical', distinct: 30 },
];

describe('missingPiece', () => {
  it('asks for a field before running a pivot', () => {
    expect(missingPiece(initialState(), columns)).toBe('field');
    expect(missingPiece(initialState(), [])).toBe('dataset');
  });

  it('is ready with one complete row field', () => {
    const s = { ...initialState(), rows: [emptyDim('region')] };
    expect(missingPiece(s, columns)).toBeNull();
  });

  it('wants a column for sum, and both sides of a ratio', () => {
    const s = { ...initialState(), rows: [emptyDim('region')], measures: [{ ...emptyMeasure(), fn: 'sum' }] };
    expect(missingPiece(s, columns)).toBe('measure');
    const r = { ...s, measures: [{ ...emptyMeasure(), kind: 'ratio' as const, numerator: 'revenue' }] };
    expect(missingPiece(r, columns)).toBe('measure');
  });

  it('checks cohorts, funnels and segments', () => {
    const base = initialState();
    expect(missingPiece({ ...base, kind: 'cohort' }, columns)).toBe('entity');
    expect(missingPiece({ ...base, kind: 'cohort', entity: 'customer' }, columns)).toBe('date');
    expect(missingPiece({ ...base, kind: 'cohort', entity: 'customer', date: 'date' }, columns)).toBeNull();
    expect(missingPiece({ ...base, kind: 'funnel', entity: 'customer' }, columns)).toBe('stepFilter');
    expect(missingPiece({ ...base, kind: 'segment_compare' }, columns)).toBe('row');
  });
});

describe('filterSpec', () => {
  it('parses numbers, lists, ranges and empty checks by column kind', () => {
    expect(filterSpec({ ...emptyFilter('units'), op: 'gt', value: '3' }, columns)).toEqual({ column: 'units', op: 'gt', value: 3 });
    expect(filterSpec({ ...emptyFilter('region'), op: 'in', value: 'north, south ,' }, columns)).toEqual({
      column: 'region',
      op: 'in',
      value: ['north', 'south'],
    });
    expect(filterSpec({ ...emptyFilter('date'), op: 'between', value: '2025-01-01', value2: '2025-02-01' }, columns)).toEqual({
      column: 'date',
      op: 'between',
      value: ['2025-01-01', '2025-02-01'],
    });
    expect(filterSpec({ ...emptyFilter('region'), op: 'is_null' }, columns)).toEqual({ column: 'region', op: 'is_null' });
  });

  it('skips an incomplete filter instead of sending it', () => {
    expect(filterSpec(emptyFilter(), columns)).toBeNull();
    expect(filterSpec({ ...emptyFilter('units'), op: 'eq', value: 'abc' }, columns)).toBeNull();
    expect(filterSpec({ ...emptyFilter('units'), op: 'between', value: '1' }, columns)).toBeNull();
  });
});

describe('buildSpec', () => {
  it('builds a pivot with date bucket, top N with other, percent and totals', () => {
    const s = {
      ...initialState(),
      rows: [{ ...emptyDim('date'), shape: 'bucket' as const, unit: 'month' }],
      columns: [{ ...emptyDim('region'), topN: '3', other: true }],
      measures: [{ ...emptyMeasure(), fn: 'sum', column: 'units' }, { ...emptyMeasure(), kind: 'metric' as const, metric: 'revenue' }],
      percentOf: 'row' as const,
      totalColumns: false,
    };
    expect(buildSpec(s, columns)).toEqual({
      kind: 'pivot',
      rows: [{ column: 'date', bucket: 'month' }],
      columns: [{ column: 'region', top_n: 3, other: true }],
      measures: [{ fn: 'sum', column: 'units' }, { fn: 'metric', metric: 'revenue' }],
      filters: [],
      totals: { rows: true, columns: false, subtotals: false },
      percent_of: 'row',
    });
  });

  it('builds a ratio and numeric bins', () => {
    const s = {
      ...initialState(),
      rows: [{ ...emptyDim('units'), shape: 'bins' as const, bins: 5 }],
      measures: [{ ...emptyMeasure(), kind: 'ratio' as const, numerator: 'revenue', denominator: 'units' }],
    };
    const spec = buildSpec(s, columns) as { rows: unknown; measures: unknown };
    expect(spec.rows).toEqual([{ column: 'units', bins: 5 }]);
    expect(spec.measures).toEqual([
      { fn: 'ratio', numerator: { fn: 'sum', column: 'revenue' }, denominator: { fn: 'sum', column: 'units' } },
    ]);
  });

  it('builds segment compare, cohort and funnel specs', () => {
    const seg = {
      ...initialState(),
      kind: 'segment_compare' as const,
      rows: [emptyDim('region')],
      segments: [
        { name: 'North', filters: [{ ...emptyFilter('region'), value: 'north' }] },
        { name: 'South', filters: [{ ...emptyFilter('region'), value: 'south' }] },
      ] as [{ name: string; filters: ReturnType<typeof emptyFilter>[] }, { name: string; filters: ReturnType<typeof emptyFilter>[] }],
    };
    expect(buildSpec(seg, columns)).toMatchObject({
      kind: 'segment_compare',
      segments: [
        { name: 'North', filters: [{ column: 'region', op: 'eq', value: 'north' }] },
        { name: 'South', filters: [{ column: 'region', op: 'eq', value: 'south' }] },
      ],
    });
    expect(buildSpec({ ...initialState(), kind: 'cohort', entity: 'customer', date: 'date', cohortValue: 'revenue' }, columns)).toEqual({
      kind: 'cohort',
      entity: 'customer',
      date: 'date',
      period: 'month',
      periods: 6,
      percent: true,
      filters: [],
      value: { fn: 'sum', column: 'revenue' },
    });
    const fun = buildSpec(
      {
        ...initialState(),
        kind: 'funnel',
        entity: 'customer',
        steps: [
          { name: 'Seen', filters: [{ ...emptyFilter('units'), op: 'gte', value: '1' }] },
          { name: 'Bought', filters: [{ ...emptyFilter('units'), op: 'gte', value: '5' }] },
        ],
      },
      columns,
    ) as { steps: unknown[]; date?: string };
    expect(fun.steps).toHaveLength(2);
    expect(fun.date).toBeUndefined();
  });
});

describe('stateFromSpec', () => {
  it('round-trips a pivot', () => {
    const s = {
      ...initialState(),
      rows: [{ ...emptyDim('date'), shape: 'part' as const, unit: 'weekday' }],
      columns: [{ ...emptyDim('region'), topN: '2', other: false }],
      measures: [{ ...emptyMeasure(), fn: 'mean', column: 'units' }],
      filters: [{ ...emptyFilter('units'), op: 'between', value: '1', value2: '5' }],
      percentOf: 'column' as const,
      subtotals: false,
    };
    const spec = buildSpec(s, columns);
    expect(buildSpec(stateFromSpec(spec), columns)).toEqual(spec);
  });

  it('round-trips cohort, funnel and segments, and survives junk', () => {
    for (const spec of [
      { kind: 'cohort', entity: 'customer', date: 'date', period: 'week', periods: 4, percent: false, filters: [] },
      {
        kind: 'funnel',
        entity: 'customer',
        date: 'date',
        steps: [
          { name: 'a', filters: [{ column: 'units', op: 'gt', value: 1 }] },
          { name: 'b', filters: [{ column: 'units', op: 'gt', value: 2 }] },
        ],
        filters: [],
      },
      {
        kind: 'segment_compare',
        segments: [
          { name: 'a', filters: [{ column: 'region', op: 'in', value: ['n', 's'] }] },
          { name: 'b', filters: [] },
        ],
        rows: [{ column: 'region' }],
        measures: [{ fn: 'count' }],
        filters: [],
      },
    ]) {
      expect(buildSpec(stateFromSpec(spec), columns)).toEqual(spec);
    }
    expect(stateFromSpec({ kind: 'pivot', rows: 'x', measures: null }).measures).toHaveLength(1);
  });
});

describe('filters that cannot be read', () => {
  const cols = [
    { name: 'importe', kind: 'numeric' },
    { name: 'devuelto', kind: 'boolean' },
  ] as unknown as Parameters<typeof buildSpec>[1];
  const withFilter = (f: Record<string, string>) => ({
    ...initialState(),
    rows: [{ ...initialState().rows[0], column: 'importe', shape: 'value', unit: '', bins: 10, topN: '', other: false }],
    filters: [{ column: 'importe', op: 'gt', value: '', value2: '', ...f }],
  }) as unknown as Parameters<typeof buildSpec>[0];

  it('reads a decimal comma', () => {
    expect(missingPiece(withFilter({ value: '100,5' }), cols)).toBeNull();
    expect(buildSpec(withFilter({ value: '100,5' }), cols).filters).toEqual([{ column: 'importe', op: 'gt', value: 100.5 }]);
  });

  it.each<Record<string, string>>([{ value: 'abc' }, { value: '' }, { op: 'between', value: '10' }, { op: 'in', value: '1, x' }])(
    'does not run with %j',
    (f) => expect(missingPiece(withFilter(f), cols)).toBe('filterValue'),
  );

  it('reads yes and no in words', () => {
    const spec = (value: string) => buildSpec(withFilter({ column: 'devuelto', op: 'eq', value }), cols).filters;
    expect(spec('sí')).toEqual([{ column: 'devuelto', op: 'eq', value: true }]);
    expect(spec('no')).toEqual([{ column: 'devuelto', op: 'eq', value: false }]);
    expect(missingPiece(withFilter({ column: 'devuelto', op: 'eq', value: 'quizá' }), cols)).toBe('filterValue');
  });
});
