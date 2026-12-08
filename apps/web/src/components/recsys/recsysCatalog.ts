/** Read a product list (CSV) into the rows the catalogue route takes. Pure, no network. */

import type { CatalogItem } from './recsysTypes';

const ALIASES = {
  item: ['item', 'product', 'product_id', 'sku', 'id', 'producto', 'producto_id', 'referencia'],
  available: ['available', 'in_stock', 'instock', 'stock', 'disponible', 'en_stock'],
  discontinued: ['discontinued', 'descatalogado', 'retired', 'inactive'],
  category: ['category', 'categoria', 'categoría', 'family', 'familia'],
  margin: ['margin', 'margen', 'profit', 'beneficio'],
} as const;

const NO = new Set(['0', 'false', 'no', 'n', 'out', 'agotado', 'sin stock', 'f', '']);

function splitLine(line: string, sep: string): string[] {
  const out: string[] = [];
  let cur = '';
  let quoted = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quoted) {
      if (ch === '"' && line[i + 1] === '"') {
        cur += '"';
        i += 1;
      } else if (ch === '"') quoted = false;
      else cur += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === sep) {
      out.push(cur);
      cur = '';
    } else cur += ch;
  }
  out.push(cur);
  return out.map((c) => c.trim());
}

function truthy(v: string, whenBlank: boolean): boolean {
  const s = v.trim().toLowerCase();
  if (s === '') return whenBlank;
  return !NO.has(s);
}

export interface CatalogParse {
  items: CatalogItem[];
  /** The first column is the product when no header names it. */
  skipped: number;
}

/** `available` blank counts as available; `discontinued` blank as not discontinued. */
export function parseCatalogCsv(text: string): CatalogParse {
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/).filter((l) => l.trim() !== '');
  if (lines.length === 0) return { items: [], skipped: 0 };
  const head = lines[0];
  const sep = [';', '\t', ','].reduce((best, s) => (head.split(s).length > head.split(best).length ? s : best), ',');
  const names = splitLine(head, sep).map((n) => n.toLowerCase());
  const find = (key: keyof typeof ALIASES) => names.findIndex((n) => (ALIASES[key] as readonly string[]).includes(n));
  let col = {
    item: find('item'),
    available: find('available'),
    discontinued: find('discontinued'),
    category: find('category'),
    margin: find('margin'),
  };
  let body = lines.slice(1);
  if (col.item < 0) {
    // No header: the first column is the product, and the first line is data.
    col = { item: 0, available: -1, discontinued: -1, category: -1, margin: -1 };
    body = lines;
  }
  const items: CatalogItem[] = [];
  let skipped = 0;
  for (const line of body) {
    const cells = splitLine(line, sep);
    const item = (cells[col.item] ?? '').trim();
    if (!item) {
      skipped += 1;
      continue;
    }
    const marginRaw = col.margin >= 0 ? (cells[col.margin] ?? '').replace(',', '.') : '';
    const margin = marginRaw === '' ? null : Number(marginRaw);
    items.push({
      item,
      available: col.available >= 0 ? truthy(cells[col.available] ?? '', true) : true,
      discontinued: col.discontinued >= 0 ? truthy(cells[col.discontinued] ?? '', false) : false,
      category: col.category >= 0 ? (cells[col.category] ?? '') || null : null,
      margin: margin !== null && Number.isFinite(margin) ? margin : null,
    });
  }
  return { items, skipped };
}
