import type { UpliftResult } from './upliftTypes';

// A text cell starting with one of these is run as a formula by spreadsheets: prefix a single quote.
const FORMULA_PREFIXES = ['=', '+', '-', '@', '\t', '\r'];

/** One quoted CSV cell. Numbers are written as they are; text that could be a formula is defused. */
export function csvCell(v: unknown): string {
  let text = String(v ?? '');
  if (typeof v === 'string' && FORMULA_PREFIXES.some((p) => text.startsWith(p))) text = `'${text}`;
  return `"${text.replace(/"/g, '""')}"`;
}

export function csv(res: UpliftResult): string {
  const cols = res.targeting.shown_columns;
  const lines = [['row', 'uplift', ...cols].map(csvCell).join(',')];
  for (const r of res.targeting.rows) {
    lines.push([r.row, r.uplift, ...cols.map((c) => r.values[c])].map(csvCell).join(','));
  }
  return lines.join('\n');
}
