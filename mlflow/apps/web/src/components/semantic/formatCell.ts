import type { SemanticResult } from '@/api/semantic';
import { formatDecimal } from '@/i18n/format';

export function formatCell(v: string | number | null, col: SemanticResult['columns'][number]): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'number') {
    const d = col.decimals ?? (col.unit === 'percent' ? 1 : Number.isInteger(v) ? 0 : 2);
    const shown = col.unit === 'percent' ? v * 100 : v;
    const s = formatDecimal(shown, d);
    return col.unit === 'percent' ? `${s}%` : col.currency ? `${s} ${col.currency}` : s;
  }
  return v;
}
