import { describe, expect, it } from 'vitest';
import type { SemanticEntity } from '@/api/semantic';
import {
  addColumn,
  defaultRole,
  describeRequest,
  joinFilters,
  joinRequest,
  misfits,
  removeColumn,
  rolesFor,
  roleFits,
  seedColumns,
  splitFilters,
  splitRequest,
  unlistedColumns,
  updateColumn,
} from './semanticEditor';

const schema = [
  { name: 'total', kind: 'numeric' },
  { name: 'created_at', kind: 'datetime' },
  { name: 'region', kind: 'categorical' },
];
const entity: SemanticEntity = { key: 'orders', data_source_id: 'ds1' };

describe('column roles', () => {
  it('defaults follow the column kind, as the server does', () => {
    expect(schema.map((c) => defaultRole(c.kind))).toEqual(['measure', 'date', 'dimension']);
  });
  it('only offers roles that fit: measure needs a number, date needs a date', () => {
    const all = ['dimension', 'measure', 'date', 'key'] as const;
    expect(rolesFor('categorical', [...all])).toEqual(['dimension', 'key']);
    expect(rolesFor('numeric', [...all])).toEqual(['dimension', 'measure', 'key']);
    expect(rolesFor('datetime', [...all])).toEqual(['dimension', 'date', 'key']);
    expect(roleFits('measure', 'categorical')).toBe(false);
  });
  it('produces a spec the server accepts: listed once, fitting roles, labels and hidden', () => {
    let e: SemanticEntity = { ...entity, columns: seedColumns(schema) };
    e = updateColumn(e, 'region', { role: 'key', label: 'Sales region', hidden: true });
    e = updateColumn(e, 'total', { role: 'dimension' });
    expect(e.columns).toEqual([
      { name: 'total', role: 'dimension', label: null, hidden: false },
      { name: 'created_at', role: 'date', label: null, hidden: false },
      { name: 'region', role: 'key', label: 'Sales region', hidden: true },
    ]);
    expect(new Set(e.columns!.map((c) => c.name)).size).toBe(e.columns!.length);
    expect(misfits(e, schema)).toEqual([]);
  });
  it('flags roles that stopped fitting after the data changed', () => {
    const e = { ...entity, columns: [{ name: 'region', role: 'measure' as const }] };
    expect(misfits(e, schema)).toEqual(['region']);
  });
  it('adds and removes columns without duplicates', () => {
    let e: SemanticEntity = { ...entity, columns: [{ name: 'region', role: 'dimension' as const }] };
    expect(unlistedColumns(e, schema).map((c) => c.name)).toEqual(['total', 'created_at']);
    e = addColumn(e, schema[0]!);
    expect(addColumn(e, schema[0]!).columns).toHaveLength(2);
    expect(e.columns![1]).toMatchObject({ name: 'total', role: 'measure' });
    expect(removeColumn(e, 'region').columns).toHaveLength(1);
  });
});

describe('measure filters', () => {
  const cols = [
    { name: 'region', kind: 'categorical' as const, distinct: 3 },
    { name: 'total', kind: 'numeric' as const, distinct: 9 },
  ];
  it('reads the Ask-your-data grammar into editor rows and keeps date-part filters aside', () => {
    const { editable, kept } = splitFilters([
      { column: 'region', op: 'in', value: ['a', 'b'] },
      { column: 'created_at', part: 'month', op: 'eq', value: 12 },
    ]);
    expect(editable).toHaveLength(1);
    expect(editable[0]).toMatchObject({ column: 'region', op: 'in', value: 'a, b' });
    expect(kept).toHaveLength(1);
  });
  it('writes complete rows back, typed by the column, and drops incomplete ones', () => {
    const rows = [
      { column: 'total', op: 'gt', value: '100', value2: '' },
      { column: 'region', op: 'eq', value: '', value2: '' },
      { column: 'region', op: 'not_null', value: '', value2: '' },
    ];
    const out = joinFilters(rows, [{ column: 'created_at', part: 'month', op: 'eq', value: 12 }], cols);
    expect(out).toEqual([
      { column: 'created_at', part: 'month', op: 'eq', value: 12 },
      { column: 'total', op: 'gt', value: 100 },
      { column: 'region', op: 'not_null' },
    ]);
  });
});

describe('request <-> builder', () => {
  const req = {
    measures: ['revenue'],
    dimensions: [
      { entity: 'orders', column: 'created_at', level: 'month' as const },
      { entity: 'orders', column: 'region' },
    ],
    filters: [{ entity: 'orders', column: 'region', op: 'eq', value: 'north' }],
    order: [{ by: 'revenue', direction: 'desc' as const }],
    limit: 10,
  };
  it('fills the builder with the first dimension and keeps the rest', () => {
    const b = splitRequest(req);
    expect(b).toMatchObject({ picked: ['revenue'], dim: 'orders|created_at', level: 'month' });
    expect(b.rest.dimensions).toHaveLength(1);
    expect(b.rest.limit).toBe(10);
  });
  it('sends back the same request, so nothing the question asked for is lost', () => {
    expect(joinRequest(splitRequest(req), true)).toEqual(req);
  });
  it('keeps a hierarchy dimension out of the single-dimension picker', () => {
    const b = splitRequest({ measures: ['m'], dimensions: [{ hierarchy: 'time', level: 'year' }] });
    expect(b.dim).toBe('');
    expect(joinRequest(b, false).dimensions).toEqual([{ hierarchy: 'time', level: 'year' }]);
  });
  it('defaults the limit and omits empty filters', () => {
    expect(joinRequest(splitRequest({ measures: ['m'] }), false)).toEqual({ measures: ['m'], dimensions: [], limit: 200 });
  });
  it('describes the request in words', () => {
    const words = { measures: 'Measures', groupBy: 'Grouped by', filters: 'Filters', order: 'Sorted by', limit: 'Up to rows', asc: 'asc', desc: 'desc' };
    const lines = describeRequest(req, { measures: { revenue: 'Revenue' } }, words);
    expect(lines[0]).toBe('Measures: Revenue');
    expect(lines).toContain('Grouped by: orders.created_at (month), orders.region');
    expect(lines).toContain('Filters: orders.region eq north');
    expect(lines).toContain('Sorted by: Revenue desc');
    expect(lines).toContain('Up to rows: 10');
  });
});
