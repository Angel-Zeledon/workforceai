import { describe, expect, it } from 'vitest';
import { buildSpec, collectParams, emptyBuilder, placeholdersIn, stateFromSpec, syncParams } from './queryUtils';

describe('placeholdersIn', () => {
  it('finds :name once each and skips quoted text and casts', () => {
    expect(placeholdersIn("SELECT a::int FROM t WHERE x = :min AND y = ':nope' AND z > :min OR w = :max")).toEqual([
      'min',
      'max',
    ]);
  });
});

describe('syncParams', () => {
  it('keeps known definitions and adds new ones as text', () => {
    const out = syncParams([{ name: 'a', type: 'integer' }, { name: 'gone', type: 'text' }], 'x = :a AND y = :b');
    expect(out).toEqual([
      { name: 'a', type: 'integer' },
      { name: 'b', type: 'text' },
    ]);
  });
});

describe('collectParams', () => {
  it('sends what was typed (the server checks the type) and leaves empty ones out', () => {
    const out = collectParams(
      [
        { name: 'n', type: 'integer' },
        { name: 'e', type: 'text' },
      ],
      { n: '5', e: '' },
    );
    expect(out.n).toBe('5');
    expect('e' in out).toBe(false);
  });
});

describe('buildSpec / stateFromSpec', () => {
  it('round-trips a design with a parameter filter and a between filter', () => {
    const state = {
      ...emptyBuilder('sales'),
      columns: ['region'],
      aggregates: [{ fn: 'sum' as const, column: 'units', as: 'total' }],
      filters: [
        { column: 'units', op: 'gt' as const, value: '', value2: '', param: 'min' },
        { column: 'price', op: 'between' as const, value: '1', value2: '5', param: '' },
        { column: 'region', op: 'eq' as const, value: '', value2: '', param: '' },
      ],
      groupBy: ['region'],
      orderBy: [{ by: 'total', direction: 'desc' as const }],
    };
    const cols = [
      { name: 'units', type: 'integer' as const },
      { name: 'price', type: 'number' as const },
      { name: 'region', type: 'text' as const },
    ];
    const spec = buildSpec(state, cols);
    expect(spec.filters).toHaveLength(2); // the empty filter is dropped
    expect(spec.filters![0]).toEqual({ column: 'units', op: 'gt', value: { param: 'min' } });
    expect(spec.filters![1]).toEqual({ column: 'price', op: 'between', value: [1, 5] });
    const back = stateFromSpec(spec);
    expect(back.filters[0]!.param).toBe('min');
    expect(back.filters[1]!.value2).toBe('5');
    expect(back.groupBy).toEqual(['region']);
  });
});
