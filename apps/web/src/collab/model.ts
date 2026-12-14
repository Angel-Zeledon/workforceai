/**
 * The notebook as a Yjs document, and back.
 *
 * Layout: `cells` is a Y.Array of Y.Map `{id, type, source: Y.Text, meta}`; `nb` is a Y.Map holding
 * the notebook's own fields (`nbformat`, `nbformat_minor`, `metadata`). A cell is identified by its
 * own `id` (nbformat 4.5), so comments and cursors follow a cell when it moves. Outputs are not part
 * of the shared document: each person runs cells in their own kernel.
 */
import * as Y from 'yjs';
import { diffText } from './textdiff';

export type CellType = 'code' | 'markdown' | 'raw';

export interface CellView {
  id: string;
  type: CellType;
  source: string;
}

/** Transaction origins: lets observers tell where a change came from. */
export const ORIGIN = { seed: 'seed', remote: 'remote', bridge: 'bridge', ui: 'ui' } as const;

type Json = Record<string, unknown>;

export function newCellId(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === 'function') return c.randomUUID().replace(/-/g, '').slice(0, 12);
  return Math.random().toString(16).slice(2, 14).padEnd(12, '0');
}

export function cellsArray(doc: Y.Doc): Y.Array<Y.Map<unknown>> {
  return doc.getArray<Y.Map<unknown>>('cells');
}

export function nbMap(doc: Y.Doc): Y.Map<unknown> {
  return doc.getMap<unknown>('nb');
}

export function isSeeded(doc: Y.Doc): boolean {
  return nbMap(doc).has('nbformat');
}

function asType(v: unknown): CellType {
  return v === 'markdown' || v === 'raw' ? v : 'code';
}

export function sourceText(src: unknown): string {
  if (Array.isArray(src)) return src.map((s) => String(s)).join('');
  return typeof src === 'string' ? src : '';
}

function makeCell(c: { id: string; type: CellType; source: string; meta?: Json }): Y.Map<unknown> {
  const m = new Y.Map<unknown>();
  m.set('id', c.id);
  m.set('type', c.type);
  const t = new Y.Text();
  t.insert(0, c.source);
  m.set('source', t);
  m.set('meta', c.meta ?? {});
  return m;
}

/** Fill an empty document from an .ipynb. Gives every cell an id. */
export function seedDoc(doc: Y.Doc, ipynb: Json): void {
  doc.transact(() => {
    const nb = nbMap(doc);
    nb.set('nbformat', typeof ipynb.nbformat === 'number' ? ipynb.nbformat : 4);
    nb.set('nbformat_minor', typeof ipynb.nbformat_minor === 'number' ? Math.max(ipynb.nbformat_minor, 5) : 5);
    nb.set('metadata', (ipynb.metadata as Json | undefined) ?? {});
    const seen = new Set<string>();
    const cells = Array.isArray(ipynb.cells) ? (ipynb.cells as Json[]) : [];
    const made = cells.map((raw) => {
      let id = typeof raw.id === 'string' && raw.id && !seen.has(raw.id) ? raw.id : newCellId();
      while (seen.has(id)) id = newCellId();
      seen.add(id);
      return makeCell({
        id,
        type: asType(raw.cell_type),
        source: sourceText(raw.source),
        meta: (raw.metadata as Json | undefined) ?? {},
      });
    });
    cellsArray(doc).push(made);
  }, ORIGIN.seed);
}

export function cellsOf(doc: Y.Doc): CellView[] {
  return cellsArray(doc)
    .toArray()
    .map((m) => ({
      id: String(m.get('id')),
      type: asType(m.get('type')),
      source: (m.get('source') as Y.Text | undefined)?.toString() ?? '',
    }));
}

export function findCell(doc: Y.Doc, id: string): { index: number; map: Y.Map<unknown> } | null {
  const arr = cellsArray(doc);
  for (let i = 0; i < arr.length; i++) {
    const m = arr.get(i);
    if (m.get('id') === id) return { index: i, map: m };
  }
  return null;
}

/** The document as an .ipynb (no outputs: they are not shared). */
export function toIpynb(doc: Y.Doc): Json {
  const nb = nbMap(doc);
  return {
    nbformat: nb.get('nbformat') ?? 4,
    nbformat_minor: nb.get('nbformat_minor') ?? 5,
    metadata: nb.get('metadata') ?? {},
    cells: cellsArray(doc)
      .toArray()
      .map((m) => {
        const type = asType(m.get('type'));
        const base: Json = {
          cell_type: type,
          id: m.get('id'),
          metadata: (m.get('meta') as Json | undefined) ?? {},
          source: (m.get('source') as Y.Text).toString(),
        };
        return type === 'code' ? { ...base, outputs: [], execution_count: null } : base;
      }),
  };
}

/** Write `next` into a Y.Text as the smallest change. */
export function setText(t: Y.Text, next: string): boolean {
  const sp = diffText(t.toString(), next);
  if (!sp) return false;
  if (sp.end > sp.start) t.delete(sp.start, sp.end - sp.start);
  if (sp.text) t.insert(sp.start, sp.text);
  return true;
}

export function insertCellAfter(doc: Y.Doc, afterId: string | null, cell: CellView, origin: string = ORIGIN.ui): void {
  doc.transact(() => {
    const arr = cellsArray(doc);
    let at = 0;
    if (afterId) {
      const hit = findCell(doc, afterId);
      at = hit ? hit.index + 1 : arr.length;
    }
    arr.insert(at, [makeCell(cell)]);
  }, origin);
}

export function deleteCell(doc: Y.Doc, id: string, origin: string = ORIGIN.ui): void {
  doc.transact(() => {
    const hit = findCell(doc, id);
    if (hit) cellsArray(doc).delete(hit.index, 1);
  }, origin);
}

/** Move a cell after another (or to the top). A move is a delete plus an insert of a copy. */
export function moveCellAfter(doc: Y.Doc, id: string, afterId: string | null, origin: string = ORIGIN.ui): void {
  doc.transact(() => {
    const hit = findCell(doc, id);
    if (!hit) return;
    const copy = {
      id,
      type: asType(hit.map.get('type')),
      source: (hit.map.get('source') as Y.Text).toString(),
      meta: (hit.map.get('meta') as Json | undefined) ?? {},
    };
    cellsArray(doc).delete(hit.index, 1);
    const arr = cellsArray(doc);
    let at = 0;
    if (afterId) {
      const prev = findCell(doc, afterId);
      at = prev ? prev.index + 1 : arr.length;
    }
    arr.insert(at, [makeCell(copy)]);
  }, origin);
}

export function setCellType(doc: Y.Doc, id: string, type: CellType, origin: string = ORIGIN.ui): void {
  doc.transact(() => findCell(doc, id)?.map.set('type', type), origin);
}

export function setCellSource(doc: Y.Doc, id: string, source: string, origin: string = ORIGIN.ui): void {
  doc.transact(() => {
    const hit = findCell(doc, id);
    if (hit) setText(hit.map.get('source') as Y.Text, source);
  }, origin);
}

/** First line of a cell: the quote a comment thread keeps. */
export function firstLine(source: string): string {
  return source.split('\n').find((l) => l.trim() !== '')?.slice(0, 200) ?? '';
}

export function base64Of(bytes: Uint8Array): string {
  let bin = '';
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) bin += String.fromCharCode(...bytes.subarray(i, i + step));
  return btoa(bin);
}

export function bytesOf(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
