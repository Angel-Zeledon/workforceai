/** How a pivot result's cells are shown and exported. Pure, tested without a DOM. */
import type { GridRow, PivotResult } from '@/api/pivot';
import { EMPTY_VALUE, formatNumber, formatPercent } from '@/i18n/format';

/** Whether the cells of leaf column `i` hold fractions (shown as percentages). */
export function leafIsPercent(r: PivotResult, i: number): boolean {
  const leaf = r.leaves[i];
  if (!leaf) return false;
  if (r.kind === 'funnel') return leaf.id === 'of_first' || leaf.id === 'of_previous';
  if (r.kind === 'cohort') return leaf.id !== 'size' && !!r.measures[0]?.percent;
  if (r.kind === 'segment_compare' && leaf.role === 'change') return true;
  return !!r.measures.find((m) => m.alias === leaf.measure)?.percent;
}

export function formatCell(value: number | string | null | undefined, percent: boolean): string {
  if (value === null || value === undefined) return EMPTY_VALUE;
  if (typeof value === 'string') return value;
  return percent ? formatPercent(value) : formatNumber(value, { maximumFractionDigits: 2 });
}

const q = (s: string): string => (/[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);

/** Plain header text of each leaf column: the path of its header cells joined by " / ". */
export function leafLabels(r: PivotResult, total: string): string[] {
  const out: string[] = r.leaves.map(() => '');
  for (const level of r.header_levels) {
    let at = 0;
    for (const h of level) {
      const text = h.total ? total : h.label;
      for (let k = at; k < Math.min(at + h.span, out.length); k++) {
        if (text) out[k] = out[k] ? `${out[k]} / ${text}` : text;
      }
      at += h.span;
    }
  }
  return out;
}

export function rowKeys(row: GridRow, dims: number, total: string): string[] {
  if (row.type === 'total') return [total, ...Array(Math.max(dims - 1, 0)).fill('')];
  return Array.from({ length: dims }, (_, i) => row.keys[i] ?? '');
}

/** CSV of the grid, numbers unformatted (fractions stay fractions) so it opens in a spreadsheet. */
export function gridToCsv(r: PivotResult, total: string): string {
  const dims = r.row_dims.length;
  const head = [...r.row_dims.map((d) => d.label), ...leafLabels(r, total)].map(q).join(',');
  const lines = r.rows.map((row) =>
    [...rowKeys(row, dims, total), ...row.cells.map((c) => (c === null ? '' : String(c)))].map(q).join(','),
  );
  return [head, ...lines].join('\n');
}
