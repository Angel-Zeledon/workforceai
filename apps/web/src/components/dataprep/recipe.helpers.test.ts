import { describe, expect, it } from 'vitest';
import type { Recipe } from '@/api/dataprep';
import {
  aliasFor,
  defaultSource,
  newStep,
  nextStepId,
  parseValue,
  recipeComplete,
  removeInput,
  removeStep,
  sourcesFor,
  stepComplete,
  toPayload,
  valueText,
} from './recipe.helpers';

const base = (): Recipe => ({
  version: 1,
  target: null,
  inputs: [
    { alias: 'orders', data_source_id: 'a' },
    { alias: 'customers', data_source_id: 'b' },
  ],
  steps: [],
});

describe('aliasFor', () => {
  it('makes a usable, unique name from a file name', () => {
    expect(aliasFor('Orders 2024.csv', [])).toBe('Orders_2024');
    expect(aliasFor('orders.csv', ['orders'])).toBe('orders_2');
    expect(aliasFor('2024 sales', [])).toMatch(/^[A-Za-z]/);
    expect(aliasFor('---', [])).toMatch(/^[A-Za-z][A-Za-z0-9_]*$/);
  });
});

describe('steps', () => {
  it('a new step reads the last step, or the first input', () => {
    let r = base();
    const s1 = newStep('filter', r);
    expect(s1).toMatchObject({ id: 's1', source: 'orders' });
    r = { ...r, steps: [s1] };
    expect(defaultSource(r)).toBe('s1');
    const j = newStep('join', r);
    expect(j).toMatchObject({ id: 's2', source: 's1', with: 'orders' });
  });

  it('ids skip the names already taken', () => {
    const r = base();
    r.inputs.push({ alias: 's1', data_source_id: 'c' });
    expect(nextStepId(r)).toBe('s2');
  });

  it('removing a step reconnects what read it', () => {
    let r = base();
    const a = { ...newStep('sort', r), id: 'a' };
    r = { ...r, steps: [a] };
    const b = { ...newStep('filter', r), id: 'b' };
    r = { ...r, steps: [a, b] };
    const c = { ...newStep('join', r), id: 'c', with: 'a' };
    r = { ...r, steps: [a, b, c] };
    const out = removeStep(r, 'a');
    expect(out.steps.map((s) => s.id)).toEqual(['b', 'c']);
    expect(out.steps[0]!.source).toBe('orders');
    expect(out.steps[1]!.with).toBe('orders');
  });

  it('removing an input removes the steps that need it', () => {
    let r = base();
    const j = newStep('join', r); // reads orders, with customers
    r = { ...r, steps: [j] };
    expect(removeInput(r, 'customers').steps).toHaveLength(0);
    expect(removeInput(r, 'orders').inputs.map((i) => i.alias)).toEqual(['customers']);
  });

  it('a step can read inputs and earlier steps only', () => {
    let r = base();
    const a = newStep('sort', r);
    r = { ...r, steps: [a] };
    const b = newStep('filter', r);
    r = { ...r, steps: [a, b] };
    expect(sourcesFor(r, 's1')).toEqual(['orders', 'customers']);
    expect(sourcesFor(r, 's2')).toEqual(['orders', 'customers', 's1']);
  });
});

describe('completeness', () => {
  const r = base();
  it('new steps start incomplete where the user must choose', () => {
    expect(stepComplete(newStep('join', r))).toBe(false);
    expect(stepComplete(newStep('filter', r))).toBe(false);
    expect(stepComplete(newStep('compute', r))).toBe(false);
    expect(stepComplete(newStep('dedupe', r))).toBe(true);
    expect(stepComplete(newStep('sample', r))).toBe(true);
  });

  it('knows when a join, filter, group and compute are filled in', () => {
    expect(stepComplete({ ...newStep('join', r), keys: [{ left: 'cust', right: 'id' }] })).toBe(true);
    expect(
      stepComplete({
        ...newStep('join', r),
        keys: [],
        as_of: { left: 'd', right: 'e', direction: 'backward' },
      }),
    ).toBe(true);
    expect(stepComplete({ ...newStep('filter', r), conditions: [{ column: 'a', operator: 'is_null' }] })).toBe(true);
    expect(stepComplete({ ...newStep('filter', r), conditions: [{ column: 'a', operator: 'eq', value: '' }] })).toBe(false);
    expect(stepComplete({ ...newStep('group_by', r), aggregations: [{ fn: 'sum', column: '*' }] })).toBe(false);
    expect(stepComplete({ ...newStep('group_by', r), aggregations: [{ fn: 'count', column: '*' }] })).toBe(true);
    expect(stepComplete({ ...newStep('compute', r), name: 'x', expression: '1' })).toBe(true);
  });

  it('a recipe needs inputs, steps and every step filled in', () => {
    expect(recipeComplete(r)).toBe(false);
    expect(recipeComplete({ ...r, steps: [newStep('dedupe', r)] })).toBe(true);
    expect(recipeComplete({ ...r, steps: [newStep('dedupe', r), newStep('join', r)] })).toBe(false);
  });
});

describe('payload', () => {
  it('trims the target and blanks empty names', () => {
    const r = base();
    const g = { ...newStep('group_by', r), aggregations: [{ fn: 'sum' as const, column: 'a', as: '  ' }] };
    const out = toPayload({ ...r, target: '  churn ', steps: [g] });
    expect(out.target).toBe('churn');
    expect((out.steps[0]!.aggregations ?? [])[0]!.as).toBeNull();
    expect(toPayload({ ...r, target: ' ' }).target).toBeNull();
  });

  it('value boxes round-trip', () => {
    expect(parseValue('a, b ,,c', true)).toEqual(['a', 'b', 'c']);
    expect(parseValue('a, b', false)).toBe('a, b');
    expect(valueText(['a', 'b'])).toBe('a, b');
    expect(valueText(null)).toBe('');
    expect(valueText(3)).toBe('3');
  });
});
