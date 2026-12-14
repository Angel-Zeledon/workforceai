import { describe, expect, it } from 'vitest';
import type { PivotResult } from '@/api/pivot';
import { formatCell, gridToCsv, leafIsPercent, leafLabels } from './gridFormat';

const base = {
  chart: { x: [], x_kind: 'category', series: [], suggested: 'bar', truncated_series: false },
  meta: { input_rows: 4, matched_rows: 4, truncated_input: false, elapsed_ms: 1, cells: 4, metrics: [] },
};

const pivot: PivotResult = {
  ...base,
  kind: 'pivot',
  row_dims: [{ label: 'region', column: 'region', kind: 'category' }],
  header_levels: [
    [
      { label: 'A', span: 1 },
      { label: 'Total', span: 1, total: true },
    ],
  ],
  leaves: [
    { id: 'A|0', measure: 'units', total: false },
    { id: 'total|0', measure: 'units', total: true },
  ],
  rows: [
    { type: 'data', keys: ['north, east'], cells: [0.25, 1] },
    { type: 'total', keys: [], cells: [null, 2] },
  ],
  measures: [{ alias: 'units', fn: 'sum', percent: true, value: 'number' }],
};

describe('grid format', () => {
  it('finds percent leaves per kind', () => {
    expect(leafIsPercent(pivot, 0)).toBe(true);
    expect(leafIsPercent({ ...pivot, kind: 'funnel', leaves: [{ id: 'of_first', measure: 'x', total: false }] }, 0)).toBe(true);
    expect(leafIsPercent({ ...pivot, kind: 'funnel', leaves: [{ id: 'entities', measure: 'x', total: false }] }, 0)).toBe(false);
    const cohort = { ...pivot, kind: 'cohort' as const, leaves: [{ id: 'size', measure: 'size', total: false }, { id: 'p0', measure: '0', total: false }] };
    expect(leafIsPercent(cohort, 0)).toBe(false);
    expect(leafIsPercent(cohort, 1)).toBe(true);
    expect(leafIsPercent({ ...pivot, leaves: [] }, 3)).toBe(false);
  });

  it('formats empty, text and numbers', () => {
    expect(formatCell(null, false)).toBe('—');
    expect(formatCell('2025-01', false)).toBe('2025-01');
    expect(formatCell(0.256, true)).toMatch(/25[.,]6\s?%/);
  });

  it('joins the header path per leaf', () => {
    expect(leafLabels(pivot, 'Total')).toEqual(['A', 'Total']);
  });

  it('exports a quoted CSV with raw numbers', () => {
    expect(gridToCsv(pivot, 'Total')).toBe('region,A,Total\n"north, east",0.25,1\nTotal,,2');
  });
});
