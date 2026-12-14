/** Parse pasted CSV / TSV text into named columns (all in the browser, nothing is sent until Run). */

export type Cell = number | string | null;

export interface ParsedTable {
  names: string[];
  columns: Record<string, Cell[]>;
  rows: number;
}

function splitLine(line: string, sep: string): string[] {
  const out: string[] = [];
  let cur = '';
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]!;
    if (quoted) {
      if (ch === '"' && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else cur += ch;
    } else if (ch === '"' && cur === '') quoted = true;
    else if (ch === sep) {
      out.push(cur);
      cur = '';
    } else cur += ch;
  }
  out.push(cur);
  return out.map((c) => c.trim());
}

function detectSeparator(first: string): string {
  if (first.includes('\t')) return '\t';
  const semi = (first.match(/;/g) ?? []).length;
  const comma = (first.match(/,/g) ?? []).length;
  if (semi > comma) return ';';
  if (comma > 0) return ',';
  return /\s{2,}| /.test(first.trim()) ? ' ' : ',';
}

const isNumeric = (raw: string) => raw !== '' && Number.isFinite(Number(raw));

function toCell(raw: string): Cell {
  if (raw === '') return null;
  return isNumeric(raw) ? Number(raw) : raw;
}

/** Header row is detected when any first-row cell is not a number. Returns null when there is no data. */
export function parseTable(text: string, maxRows = 200_000): ParsedTable | null {
  const lines = text.split(/\r?\n/).filter((l) => l.trim() !== '');
  if (lines.length === 0) return null;
  const sep = detectSeparator(lines[0]!);
  const rows = lines.slice(0, maxRows + 1).map((l) => (sep === ' ' ? l.trim().split(/\s+/) : splitLine(l, sep)));
  const width = Math.max(...rows.map((r) => r.length));
  const head = rows[0]!;
  const hasHeader = head.some((c) => !isNumeric(c));
  const names: string[] = [];
  for (let i = 0; i < width; i++) {
    let base = hasHeader && head[i] ? head[i]! : `col${i + 1}`;
    while (names.includes(base)) base += '_';
    names.push(base);
  }
  const body = hasHeader ? rows.slice(1) : rows;
  if (body.length === 0) return null;
  const columns: Record<string, Cell[]> = {};
  names.forEach((n, i) => {
    columns[n] = body.map((r) => toCell(r[i] ?? ''));
  });
  return { names, columns, rows: body.length };
}

/** Columns picked by name, in the order given. */
export function pickColumns(t: ParsedTable, select: string[] | null): Record<string, Cell[]> {
  if (!select || select.length === 0) return t.columns;
  return Object.fromEntries(select.filter((n) => n in t.columns).map((n) => [n, t.columns[n]!]));
}
