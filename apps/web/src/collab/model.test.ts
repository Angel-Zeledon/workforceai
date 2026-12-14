import { describe, expect, it } from 'vitest';
import * as Y from 'yjs';
import {
  base64Of,
  bytesOf,
  cellsOf,
  deleteCell,
  firstLine,
  insertCellAfter,
  isSeeded,
  moveCellAfter,
  seedDoc,
  setCellSource,
  setCellType,
  toIpynb,
} from './model';

const NB = {
  nbformat: 4,
  nbformat_minor: 4,
  metadata: { kernelspec: { name: 'python3' } },
  cells: [
    { cell_type: 'code', id: 'a', metadata: {}, source: ['x = 1\n', 'y = 2'], outputs: [{ big: 1 }], execution_count: 3 },
    { cell_type: 'markdown', metadata: {}, source: '# title' },
    { cell_type: 'code', id: 'a', metadata: { tags: ['parameters'] }, source: 'z' },
  ],
};

function sync(a: Y.Doc, b: Y.Doc) {
  Y.applyUpdate(b, Y.encodeStateAsUpdate(a, Y.encodeStateVector(b)));
  Y.applyUpdate(a, Y.encodeStateAsUpdate(b, Y.encodeStateVector(a)));
}

describe('notebook as a Yjs document', () => {
  it('seeds, gives every cell a unique id and drops outputs', () => {
    const doc = new Y.Doc();
    expect(isSeeded(doc)).toBe(false);
    seedDoc(doc, NB);
    expect(isSeeded(doc)).toBe(true);
    const cells = cellsOf(doc);
    expect(cells.map((c) => c.source)).toEqual(['x = 1\ny = 2', '# title', 'z']);
    expect(new Set(cells.map((c) => c.id)).size).toBe(3);
    expect(cells[0].id).toBe('a');
    const out = toIpynb(doc) as { cells: Record<string, unknown>[]; nbformat_minor: number };
    expect(out.nbformat_minor).toBe(5);
    expect(out.cells[0]).toMatchObject({ cell_type: 'code', outputs: [], execution_count: null, source: 'x = 1\ny = 2' });
    expect(out.cells[1]).not.toHaveProperty('outputs');
    expect(out.cells[2].metadata).toEqual({ tags: ['parameters'] });
  });

  it('inserts, moves, retypes and deletes cells by id', () => {
    const doc = new Y.Doc();
    seedDoc(doc, { ...NB, cells: [{ id: 'a', cell_type: 'code', source: '1' }, { id: 'b', cell_type: 'code', source: '2' }] });
    insertCellAfter(doc, 'a', { id: 'n', type: 'markdown', source: 'mid' });
    expect(cellsOf(doc).map((c) => c.id)).toEqual(['a', 'n', 'b']);
    moveCellAfter(doc, 'b', null);
    expect(cellsOf(doc).map((c) => c.id)).toEqual(['b', 'a', 'n']);
    expect(cellsOf(doc)[0].source).toBe('2');
    setCellType(doc, 'a', 'raw');
    expect(cellsOf(doc)[1].type).toBe('raw');
    deleteCell(doc, 'n');
    expect(cellsOf(doc).map((c) => c.id)).toEqual(['b', 'a']);
  });

  it('merges concurrent edits of the same cell without losing either', () => {
    const a = new Y.Doc();
    seedDoc(a, { ...NB, cells: [{ id: 'c', cell_type: 'code', source: 'hello world' }] });
    const b = new Y.Doc();
    sync(a, b);
    setCellSource(a, 'c', 'HELLO world');
    setCellSource(b, 'c', 'hello world!!');
    sync(a, b);
    expect(cellsOf(a)[0].source).toBe('HELLO world!!');
    expect(cellsOf(b)[0].source).toBe('HELLO world!!');
  });

  it('merges a cell added by one person with a cell deleted by another', () => {
    const a = new Y.Doc();
    seedDoc(a, { ...NB, cells: [{ id: 'x', cell_type: 'code', source: '1' }, { id: 'y', cell_type: 'code', source: '2' }] });
    const b = new Y.Doc();
    sync(a, b);
    insertCellAfter(a, 'x', { id: 'new', type: 'code', source: 'n' });
    deleteCell(b, 'y');
    sync(a, b);
    expect(cellsOf(a).map((c) => c.id)).toEqual(['x', 'new']);
    expect(cellsOf(b).map((c) => c.id)).toEqual(['x', 'new']);
  });

  it('round-trips bytes through base64 and quotes the first non-empty line', () => {
    const bytes = new Uint8Array(70_000).map((_, i) => i % 256);
    expect(bytesOf(base64Of(bytes))).toEqual(bytes);
    expect(firstLine('\n\n  df = load()\nmore')).toBe('  df = load()');
    expect(firstLine('')).toBe('');
  });
});
