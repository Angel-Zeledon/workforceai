import { describe, expect, it, vi } from 'vitest';
import { createHostBridge } from '../../notebook-bridge/bridge.js';
import { applyOps, cleanOp, createCollabAdapter, readCells } from '../../notebook-bridge/collab.js';
import { NS, VERSION } from '../../notebook-bridge/protocol.js';
import { createBridgeClient } from './bridgeClient';

const APP = 'https://app.test';

function model(cells: { id: string; src: string; type?: string }[]) {
  const list = cells.map((c) => ({
    id: c.id,
    cell_type: c.type ?? 'code',
    src: c.src,
    getId() {
      return this.id;
    },
    getSource() {
      return this.src;
    },
    setSource(s: string) {
      this.src = s;
    },
  }));
  return {
    list,
    cells: list,
    insertCell: (i: number, c: { id: string; cell_type: string; source: string }) =>
      list.splice(i, 0, { ...list[0], id: c.id, cell_type: c.cell_type, src: c.source }),
    deleteCell: (i: number) => list.splice(i, 1),
    moveCell: (a: number, b: number) => list.splice(b, 0, ...list.splice(a, 1)),
  };
}

describe('page-side operations', () => {
  it('reads cells with their ids', () => {
    expect(readCells(model([{ id: 'a', src: 'x' }, { id: 'b', src: '# t', type: 'markdown' }]))).toEqual([
      { id: 'a', type: 'code', source: 'x' },
      { id: 'b', type: 'markdown', source: '# t' },
    ]);
  });

  it('applies each operation and reports the ones it skipped', () => {
    const m = model([{ id: 'a', src: 'hello' }, { id: 'b', src: 'two' }]);
    const r = applyOps(m, [
      { op: 'splice', id: 'a', from: 'hello', start: 5, end: 5, text: '!' },
      { op: 'splice', id: 'b', from: 'STALE', start: 0, end: 0, text: 'x' }, // the page has other text
      { op: 'insert', index: 1, cell: { id: 'n', type: 'markdown', source: 'new' } },
      { op: 'delete', id: 'ghost' },
      { op: 'move', id: 'b', index: 0 },
      { op: 'type', id: 'n', type: 'raw' },
      { op: 'bogus' },
    ]);
    expect(r).toEqual({ applied: 4, skipped: 3, failed: [1, 3, 6] });
    expect(m.list.map((c) => [c.id, c.src, c.cell_type])).toEqual([
      ['b', 'two', 'code'],
      ['a', 'hello!', 'code'],
      ['n', 'new', 'raw'],
    ]);
  });

  it('rejects malformed operations before touching the notebook', () => {
    expect(cleanOp({ op: 'splice', id: 'a', from: 's', start: 3, end: 1, text: '' })).toBeNull();
    expect(cleanOp({ op: 'insert', index: -1, cell: { id: 'a', type: 'code', source: '' } })).toBeNull();
    expect(cleanOp({ op: 'insert', index: 0, cell: { id: 'a', type: 'weird', source: '' } })).toBeNull();
    expect(cleanOp({ op: 'move', id: 'a', index: 1.5 })).toBeNull();
    expect(cleanOp(null)).toBeNull();
    expect(cleanOp({ op: 'delete', id: 'x'.repeat(65) })).toBeNull();
  });

  it('does not insert a cell whose id is already there', () => {
    const m = model([{ id: 'a', src: 'x' }]);
    expect(applyOps(m, [{ op: 'insert', index: 0, cell: { id: 'a', type: 'code', source: 'y' } }]).skipped).toBe(1);
    expect(m.list).toHaveLength(1);
  });

  it('survives a JupyterLab without the optional calls', () => {
    const m = model([{ id: 'a', src: 'abc' }]);
    delete (m as Partial<typeof m>).moveCell;
    const r = applyOps(m, [{ op: 'move', id: 'a', index: 0 }]);
    expect(r.failed).toEqual([0]);
  });
});

describe('adapter watch', () => {
  it('reports a debounced change once, and stops when told', async () => {
    const m = model([{ id: 'a', src: 'x' }]);
    const handlers = new Set<() => void>();
    (m as unknown as { changed: object }).changed = {
      connect: (h: () => void) => handlers.add(h),
      disconnect: (h: () => void) => handlers.delete(h),
    };
    const emit = vi.fn();
    const ad = createCollabAdapter({ open: () => ({ model: m }), emit, debounceMs: 5, cursorMs: 1_000_000 });
    expect(ad.watch('n.ipynb', true)).toBe(true);
    handlers.forEach((h) => h());
    handlers.forEach((h) => h());
    await new Promise((r) => setTimeout(r, 30));
    expect(emit).toHaveBeenCalledTimes(1);
    expect(emit).toHaveBeenCalledWith('cells-changed', { file: 'n.ipynb', cells: [{ id: 'a', type: 'code', source: 'x' }] });
    ad.stop();
    expect(handlers.size).toBe(0);
  });

  it('says it cannot watch a model that has no change signal', () => {
    const ad = createCollabAdapter({ open: () => ({ model: model([]) }), emit: vi.fn() });
    expect(ad.watch('n.ipynb', true)).toBe(false);
  });
});

describe('through the host bridge and its client', () => {
  function wire(collab: unknown) {
    let handler: ((e: unknown) => void) | null = null;
    const parent = { postMessage: vi.fn() };
    const bridge = createHostBridge({
      win: {
        addEventListener: (_t: string, f: unknown) => {
          handler = f as (e: unknown) => void;
        },
        removeEventListener: () => undefined,
      },
      parent,
      appOrigin: APP,
      contents: { get: vi.fn(), save: vi.fn(), delete: vi.fn() },
      runCommand: vi.fn(),
      collab: collab as never,
    });
    bridge.start();
    const send = async (type: string, fields: object = {}) => {
      handler?.({ source: parent, origin: APP, data: { ns: NS, v: VERSION, type, id: 'r1', ...fields } });
      await new Promise((r) => setTimeout(r, 0));
      return parent.postMessage.mock.calls.at(-1)?.[0] as Record<string, unknown>;
    };
    return { bridge, send, parent };
  }

  it('answers cells-read, cells-apply, cells-watch and cells-mark', async () => {
    const collab = {
      read: vi.fn(() => [{ id: 'a', type: 'code', source: 'x' }]),
      apply: vi.fn(() => ({ applied: 1, skipped: 0, failed: [] })),
      watch: vi.fn(() => true),
      mark: vi.fn(() => true),
    };
    const t = wire(collab);
    expect(await t.send('cells-read', { file: 'n.ipynb' })).toMatchObject({ ok: true, cells: [{ id: 'a' }] });
    expect(await t.send('cells-apply', { file: 'n.ipynb', ops: [] })).toMatchObject({ ok: true, applied: 1, failed: [] });
    expect(await t.send('cells-watch', { file: 'n.ipynb', on: true })).toMatchObject({ ok: true });
    expect(collab.watch).toHaveBeenCalledWith('n.ipynb', true);
    expect(await t.send('cells-mark', { file: 'n.ipynb', marks: [] })).toMatchObject({ ok: true });
  });

  it('refuses a bad path and says so when co-editing is not available', async () => {
    const t = wire(undefined);
    expect(await t.send('cells-read', { file: 'n.ipynb' })).toMatchObject({ ok: false, error: 'collab_unavailable' });
    const u = wire({ read: vi.fn(), apply: vi.fn(), watch: vi.fn(), mark: vi.fn() });
    expect(await u.send('cells-read', { file: '../x.ipynb' })).toMatchObject({ ok: false, error: 'bad_path' });
  });

  it('only forwards the events it knows', () => {
    const t = wire({});
    t.bridge.emit('cursor', { file: 'n.ipynb', cursor: null });
    t.bridge.emit('load', { file: 'n.ipynb' });
    const types = t.parent.postMessage.mock.calls.map((c) => (c[0] as { type: string }).type);
    expect(types).toEqual(['ready', 'cursor']);
  });

  it('the app side validates what the page reports', () => {
    const listeners: ((e: MessageEvent) => void)[] = [];
    const frame = {} as Window;
    const client = createBridgeClient({
      origin: APP,
      frame: () => frame,
      listenOn: {
        addEventListener: (_t, fn) => listeners.push(fn),
        removeEventListener: () => undefined,
      },
      maxNotebookBytes: 1000,
    });
    const seen: unknown[] = [];
    client.onEvent((e) => seen.push(e));
    const post = (data: object, source: unknown = frame, origin = APP) =>
      listeners.forEach((fn) => fn({ source, origin, data: { ns: NS, v: VERSION, ...data } } as MessageEvent));
    post({ type: 'cells-changed', file: 'n.ipynb', cells: [{ id: 'a', type: 'code', source: 'x' }] });
    post({ type: 'cells-changed', file: 'n.ipynb', cells: [{ id: 'a', type: 'evil', source: 'x' }] });
    post({ type: 'cells-changed', file: 'n.ipynb', cells: [{ id: 'a', type: 'code', source: 'x' }, { id: 'a', type: 'code', source: 'y' }] });
    post({ type: 'cells-changed', file: 'n.ipynb', cells: [{ id: 'a', type: 'code', source: 'x' }] }, {} as Window);
    post({ type: 'cells-changed', file: 'n.ipynb', cells: [{ id: 'a', type: 'code', source: 'x' }] }, frame, 'https://evil.test');
    post({ type: 'cursor', file: 'n.ipynb', cursor: { cell: 'a', anchor: 2, head: -4 } });
    expect(seen).toEqual([
      { type: 'cells-changed', file: 'n.ipynb', cells: [{ id: 'a', type: 'code', source: 'x' }] },
      { type: 'cursor', file: 'n.ipynb', cursor: { cell: 'a', anchor: 2, head: undefined } },
    ]);
    client.dispose();
  });
});
