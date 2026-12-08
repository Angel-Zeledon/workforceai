import { describe, expect, it } from 'vitest';
import type { DriversSchema } from '@/api/types';
import { buildConfig, defaultDraft, draftIssue, refRow, segmentLabel, signedPercent } from './drivers.helpers';

const SCHEMA: DriversSchema = {
  columns: [
    { name: 'amount', kind: 'numeric', unique: 900 },
    { name: 'date', kind: 'datetime', unique: 90 },
    { name: 'region', kind: 'categorical', unique: 3, values: ['East', 'North', 'South'] },
  ],
  metrics: ['amount'],
  date_columns: ['date'],
  dimensions: ['region'],
  rows: 1000,
  llm_available: false,
  limits: { max_depth: 3, max_dimensions: 8, max_top: 50, aggs: ['sum', 'count'], units: ['week', 'month', 'quarter'] },
};

describe('drivers helpers', () => {
  it('starts with the last month against the one before when there is a date column', () => {
    const d = defaultDraft(SCHEMA);
    expect(d.mode).toBe('last_period');
    expect(buildConfig(d)).toMatchObject({
      metric: { column: 'amount', agg: 'sum' },
      date_column: 'date',
      compare: { mode: 'last_period', unit: 'month' },
      dimensions: null,
      max_depth: 2,
      min_support: 0.01,
    });
  });

  it('starts on the number and date a link named, when the table offers them', () => {
    const two = { ...SCHEMA, metrics: ['amount', 'units'], date_columns: ['date', 'shipped'] };
    expect(defaultDraft(two, { metric: 'units', date: 'shipped' })).toMatchObject({
      metricColumn: 'units',
      dateColumn: 'shipped',
      denominator: 'amount',
    });
    expect(defaultDraft(two, { metric: 'nope', date: 'nope' })).toMatchObject({ metricColumn: 'amount', dateColumn: 'date' });
  });

  it('without dates it starts on two segments of the first column', () => {
    const d = defaultDraft({ ...SCHEMA, date_columns: [] });
    expect(d.mode).toBe('segments');
    expect(d).toMatchObject({ segmentColumn: 'region', baselineValue: 'East', currentValue: 'North' });
    expect(buildConfig(d)).toMatchObject({
      date_column: null,
      compare: {
        mode: 'custom',
        baseline: { equals: { region: 'East' } },
        current: { equals: { region: 'North' } },
      },
    });
  });

  it('counts rows when no column is chosen and sends explicit dimensions', () => {
    const d = { ...defaultDraft(SCHEMA), metricColumn: '', dimensions: ['region'], mode: 'trailing' as const, days: 14 };
    expect(buildConfig(d)).toMatchObject({
      metric: { column: null, agg: 'count' },
      dimensions: ['region'],
      compare: { mode: 'trailing', days: 14 },
    });
  });

  it('asks for last year, a ratio and a price-volume-mix bridge only when they are chosen', () => {
    const schema: DriversSchema = {
      ...SCHEMA,
      metrics: ['revenue', 'units', 'profit'],
      quantity_columns: ['units'],
      product_columns: ['sku'],
    };
    const d = defaultDraft(schema);
    // A quantity column makes the bridge the default view of a revenue sum.
    expect(buildConfig(d)).toMatchObject({
      metric: { column: 'revenue', agg: 'sum' },
      pvm: { quantity: 'units', product: 'sku' },
      compare: { mode: 'last_period', unit: 'month' },
    });
    expect(buildConfig({ ...d, basis: 'year_ago' }).compare).toEqual({ mode: 'last_period', unit: 'month', basis: 'year_ago' });
    expect(buildConfig({ ...d, mode: 'trailing', basis: 'year_ago' }).compare).toEqual({ mode: 'trailing', days: 7, basis: 'year_ago' });
    expect(buildConfig({ ...d, mode: 'trailing', basis: 'auto' }).compare).toEqual({ mode: 'trailing', days: 7 });
    const margin = buildConfig({ ...d, metricColumn: 'profit', measure: 'ratio', denominator: 'revenue' });
    expect(margin.metric).toEqual({ column: 'profit', agg: 'ratio', denominator: 'revenue' });
    expect(margin.pvm).toBeUndefined();
    const ticket = buildConfig({ ...d, measure: 'average' });
    expect(ticket.metric).toEqual({ column: 'revenue', agg: 'ratio' });
    expect(buildConfig({ ...d, pvmQuantity: '' }).pvm).toBeUndefined();
    expect(buildConfig({ ...d, metricColumn: '' }).metric).toEqual({ column: null, agg: 'count' });
  });

  it('reports what is missing before the request is sent', () => {
    const d = defaultDraft(SCHEMA);
    expect(draftIssue(d)).toBeNull();
    expect(draftIssue({ ...d, dateColumn: '' })).toBe('date');
    expect(draftIssue({ ...d, mode: 'dates' })).toBe('dates');
    expect(draftIssue({ ...d, mode: 'segments', currentValue: d.baselineValue || 'x', baselineValue: d.baselineValue || 'x' })).toBe('segments');
  });

  it('labels segments and sentence references', () => {
    expect(segmentLabel({ conditions: [{ column: 'region', value: 'North' }, { column: 'channel', value: 'web' }] } as never)).toBe(
      'region = North · channel = web',
    );
    expect(refRow('segment:0')).toBe(1);
    expect(refRow('totals')).toBeNull();
    expect(signedPercent(null)).toBe('');
    expect(signedPercent(-0.08)).toMatch(/^-/);
  });
});
