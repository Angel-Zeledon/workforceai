import { describe, expect, it } from 'vitest';
import {
  barsOf,
  buildFilters,
  defaultPanel,
  formatValue,
  movePanel,
  panelProblems,
  pieSlices,
  slugId,
  splitValues,
} from './dashboards.helpers';

describe('dashboard helpers', () => {
  it('makes readable unique panel ids', () => {
    expect(slugId('Ventas por mes', [])).toBe('ventas-por-mes');
    expect(slugId('Net sales', ['net-sales'])).toBe('net-sales-2');
    expect(slugId('???', [])).toBe('panel');
  });

  it('moves a panel and ignores the ends', () => {
    expect(movePanel([1, 2, 3], 1, -1)).toEqual([2, 1, 3]);
    expect(movePanel([1, 2, 3], 0, -1)).toEqual([1, 2, 3]);
    expect(movePanel([1, 2, 3], 2, 1)).toEqual([1, 2, 3]);
  });

  it('reports what a panel still lacks', () => {
    const kpi = defaultPanel('kpi', 'a');
    expect(panelProblems(kpi, 'metric')).toEqual(['title', 'source', 'metric']);
    const bar = { ...defaultPanel('bar', 'b'), title: 'x', data_source_id: 'ds', metric: 'm' };
    expect(panelProblems(bar, 'metric')).toEqual(['group']);
    expect(panelProblems({ ...bar, group_by: { column: 'region' } }, 'metric')).toEqual([]);
    expect(panelProblems(defaultPanel('text', 't'), 'metric')).toEqual(['text']);
  });

  it('a saved SQL query panel needs the query, not a data source', () => {
    const bar = { ...defaultPanel('bar', 'q'), title: 'x' };
    expect(panelProblems(bar, 'query')).toEqual(['savedQuery']);
    expect(panelProblems({ ...bar, saved_query_id: 'q1' }, 'query')).toEqual([]);
  });

  it('checks a deployment number panel', () => {
    const base = { ...defaultPanel('kpi', 'v'), title: 'Rows' };
    expect(panelProblems(base, 'deployment')).toEqual(['deployment', 'measure']);
    const ok = { ...base, kpi_source: { deployment_id: 'd1', measure: 'volume', days: 30 } };
    expect(panelProblems(ok, 'deployment')).toEqual([]);
    expect(panelProblems({ ...ok, kpi_source: { ...ok.kpi_source, days: 0 } }, 'deployment')).toEqual(['days']);
    expect(panelProblems({ ...ok, kpi_source: { ...ok.kpi_source, days: 366 } }, 'deployment')).toEqual(['days']);
    expect(panelProblems({ ...ok, kind: 'pie' }, 'deployment')).toEqual(['deploymentKind']);
    expect(panelProblems({ ...ok, kind: 'line' }, 'deployment')).toEqual([]);
  });

  it('builds only the filters the user set', () => {
    const defs = [
      { id: 'period', type: 'date_range' as const, label: 'Period' },
      { id: 'region', type: 'categorical' as const, label: 'Region', column: 'region' },
    ];
    const none = { from: '', to: '', lastDays: '', values: {} };
    expect(buildFilters(defs, none)).toEqual({});
    expect(buildFilters(defs, { ...none, lastDays: '30', values: { region: 'n, s ,n' } })).toEqual({
      date: { last_days: 30 },
      values: { region: ['n', 's'] },
    });
    expect(buildFilters(defs, { ...none, from: '2026-01-01' }).date).toEqual({ from: '2026-01-01' });
    expect(splitValues('a,,b,a')).toEqual(['a', 'b']);
  });

  it('formats numbers by unit', () => {
    expect(formatValue(null, null, null, 'en')).toBe('-');
    expect(formatValue(0.25, 'percent', null, 'en')).toBe('25%');
    expect(formatValue(1234.5, 'money', 'USD', 'en')).toBe('$1,234.50');
    expect(formatValue('x', null, null, 'en')).toBe('x');
  });

  it('scales bars and drops non-positive pie slices', () => {
    const bars = barsOf({ columns: ['k', 'v'], series: ['v'], rows: [['a', 10], ['b', 5], ['c', -1]] });
    expect(bars.map((b) => Math.round(b.pct))).toEqual([100, 50, 10]);
    const slices = pieSlices(bars);
    expect(slices.map((s) => s.label)).toEqual(['a', 'b']);
    expect(slices[0]?.fraction).toBeCloseTo(2 / 3);
  });
});
