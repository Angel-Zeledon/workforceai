/**
 * Pure helpers of the real-results panel: read a small outcomes file
 * (`id,value[,observed_at]`) and the plain sentence for one list.
 */
import type { OutcomeItem } from '@/api/outcomes';

export type ParseError = 'empty' | 'noColumns' | 'tooMany';

const ID_NAMES = ['id', 'customer_id', 'business_id', 'id_cliente'];
const VALUE_NAMES = ['value', 'outcome', 'actual', 'resultado', 'valor'];
const DATE_NAMES = ['observed_at', 'date', 'fecha'];
/** Rows read from one file at most (sent in chunks). */
export const MAX_FILE_ROWS = 100_000;

function splitLine(line: string, sep: string): string[] {
  const out: string[] = [];
  let cur = '';
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i]!;
    if (quoted) {
      if (c === '"' && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else if (c === '"') quoted = false;
      else cur += c;
    } else if (c === '"') quoted = true;
    else if (c === sep) {
      out.push(cur);
      cur = '';
    } else cur += c;
  }
  out.push(cur);
  return out.map((v) => v.trim());
}

function pick(header: string[], names: string[]): number {
  const low = header.map((h) => h.toLowerCase());
  return names.map((n) => low.indexOf(n)).find((i) => i >= 0) ?? -1;
}

/** Outcomes from CSV text with a header row; the id and value columns are found by name, else the first two. */
export function parseOutcomes(text: string): { items: OutcomeItem[]; error: ParseError | null } {
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/).filter((l) => l.trim() !== '');
  if (lines.length < 2) return { items: [], error: 'empty' };
  const first = lines[0]!;
  const sep = [',', ';', '\t'].sort((a, b) => first.split(b).length - first.split(a).length)[0]!;
  const header = splitLine(first, sep);
  if (header.length < 2) return { items: [], error: 'noColumns' };
  let idCol = pick(header, ID_NAMES);
  let valueCol = pick(header, VALUE_NAMES);
  if (idCol < 0 || valueCol < 0 || idCol === valueCol) {
    idCol = 0;
    valueCol = 1;
  }
  const dateCol = pick(header, DATE_NAMES);
  if (lines.length - 1 > MAX_FILE_ROWS) return { items: [], error: 'tooMany' };
  const items: OutcomeItem[] = [];
  for (const line of lines.slice(1)) {
    const cells = splitLine(line, sep);
    const id = cells[idCol] ?? '';
    const value = cells[valueCol] ?? '';
    if (!id || !value) continue;
    const item: OutcomeItem = { id, value };
    const when = dateCol >= 0 ? cells[dateCol] : '';
    if (when && !Number.isNaN(Date.parse(when))) item.observed_at = new Date(when).toISOString();
    items.push(item);
  }
  return { items, error: items.length ? null : 'empty' };
}

/** `items` cut into chunks the API accepts. */
export function chunks<T>(items: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}
