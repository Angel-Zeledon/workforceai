import { describe, expect, it } from 'vitest';
import type { AskColumn, AskPlan } from '@/api/askTypes';
import {
  EMPTY_BUILDER,
  builderToPlan,
  filterValue,
  planSteps,
  planToBuilder,
  type BuilderState,
} from './askData.helpers';

const cols: AskColumn[] = [
  { name: 'date', kind: 'datetime', distinct: 100 },
  { name: 'region', kind: 'categorical', distinct: 4, samples: ['north', 'south'] },
  { name: 'units', kind: 'numeric', distinct: 20 },
  { name: 'vip', kind: 'boolean', distinct: 2 },
];

const base: BuilderState = { ...EMPTY_BUILDER, fn: 'sum', measure: 'units', by: 'region' };

describe('builderToPlan', () => {
  it('builds a grouped total, sorted high first', () => {
    const plan = builderToPlan({ ...base, chart: 'bar' }, cols);
    expect(plan).toEqual({
      filters: [],
      aggregations: [{ fn: 'sum', column: 'units', as: 'result' }],
      group_by: [{ column: 'region' }],
      sort: [{ by: 'result', direction: 'desc' }],
      limit: 20,
      chart: { type: 'bar' },
    });
  });

  it('counts rows without a column and without groups', () => {
    const plan = builderToPlan({ ...EMPTY_BUILDER }, cols);
    expect(plan?.aggregations).toEqual([{ fn: 'count', as: 'result' }]);
    expect(plan?.group_by).toEqual([]);
  });

  it('is not ready until a column is chosen or a filter is complete', () => {
    expect(builderToPlan({ ...base, measure: '' }, cols)).toBeNull();
    const f = { column: 'units', part: '' as const, op: 'gt', value: '' };
    expect(builderToPlan({ ...base, filters: [f] }, cols)).toBeNull();
    expect(builderToPlan({ ...base, filters: [{ ...f, value: 'ten' }] }, cols)).toBeNull();
  });

  it('types filter values by column kind and date part', () => {
    const month = { column: 'date', part: 'month' as const, op: 'eq', value: '12' };
    const vip = { column: 'vip', part: '' as const, op: 'eq', value: 'true' };
    const between = { column: 'units', part: '' as const, op: 'between', value: '5, 10' };
    const plan = builderToPlan({ ...base, filters: [month, vip, between] }, cols);
    expect(plan?.filters).toEqual([
      { column: 'date', part: 'month', op: 'eq', value: 12 },
      { column: 'vip', op: 'eq', value: true },
      { column: 'units', op: 'between', value: [5, 10] },
    ]);
    expect(filterValue({ ...between, value: '5' }, 'numeric')).toEqual({ ok: false });
    expect(filterValue({ column: 'region', part: '', op: 'is_null', value: '' }, 'categorical')).toEqual({
      ok: true,
      value: undefined,
    });
  });

  it('groups dates by part and numbers by bins, in natural order', () => {
    const byMonth = builderToPlan({ ...base, by: 'date', byHow: 'month' }, cols);
    expect(byMonth?.group_by).toEqual([{ column: 'date', part: 'month' }]);
    expect(byMonth?.sort).toEqual([]);
    const bins = builderToPlan({ ...base, by: 'units', byHow: 'bins:5' }, cols);
    expect(bins?.group_by).toEqual([{ column: 'units', bins: 5 }]);
  });
});

describe('planToBuilder', () => {
  it('round-trips what the builder wrote', () => {
    const state: BuilderState = {
      ...base,
      chart: 'line',
      filters: [{ column: 'region', part: '', op: 'in', value: 'north, south' }],
    };
    const plan = builderToPlan(state, cols);
    expect(planToBuilder(plan)).toEqual(state);
  });

  it('refuses shapes the builder cannot show', () => {
    expect(planToBuilder(null)).toBeNull();
    const rows: AskPlan = { select: ['units'], filters: [], sort: [], limit: 5 };
    expect(planToBuilder(rows)).toBeNull();
    const two: AskPlan = {
      filters: [],
      group_by: [{ column: 'region' }, { column: 'date', part: 'month' }],
      aggregations: [{ fn: 'count', as: 'n' }],
      sort: [],
      limit: 5,
    };
    expect(planToBuilder(two)).toBeNull();
  });
});

describe('planSteps', () => {
  const tr = (key: string, o: Record<string, unknown> = {}) =>
    `${key}${Object.keys(o).length ? ':' + Object.values(o).join('|') : ''}`;

  it('lists filters, calculation, grouping, sort and limit in order', () => {
    const plan = builderToPlan(
      { ...base, filters: [{ column: 'date', part: 'month', op: 'eq', value: '12' }] },
      cols,
    ) as AskPlan;
    const steps = planSteps(plan, tr);
    expect(steps).toHaveLength(5);
    expect(steps[0]).toContain('ask.step.filter');
    expect(steps[1]).toContain('ask.step.fn.sum');
    expect(steps[2]).toContain('ask.step.by');
    expect(steps[3]).toContain('ask.step.sort');
    expect(steps[4]).toContain('ask.step.limit');
  });
});
