/** The summary a person can copy or save: plain text and CSV. */
import type { ClassificationImpact, ErrorImpact } from './impactMath';

export interface SummaryRow {
  label: string;
  value: string;
}

/** `label: value` lines under a title, ready to paste in a message. */
export function summaryText(title: string, rows: SummaryRow[], note: string): string {
  return [title, '', ...rows.map((r) => `${r.label}: ${r.value}`), '', note].join('\n');
}

function cell(v: string): string {
  return /[",\n;]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

/** Two columns, quoted where needed; a BOM so spreadsheets read accents. */
export function summaryCsv(rows: SummaryRow[], header: [string, string]): string {
  return '\uFEFF' + [header, ...rows.map((r) => [r.label, r.value] as [string, string])].map((r) => r.map(cell).join(',')).join('\r\n') + '\r\n';
}

/** Net value at every threshold, in plain numbers (not locale formatted). */
export function curveCsv(impact: ClassificationImpact, header: [string, string, string, string]): string {
  const rows = impact.points.map((p) => [p.threshold, p.tpr, p.fpr, p.net].map((n) => String(Math.round(n * 1e6) / 1e6)));
  return '\uFEFF' + [header as string[], ...rows].map((r) => r.join(',')).join('\r\n') + '\r\n';
}

export type AnyImpact = ClassificationImpact | ErrorImpact;
