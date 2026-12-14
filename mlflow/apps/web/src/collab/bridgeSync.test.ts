import { afterEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { createCollabAdapter } from '../../notebook-bridge/collab.js';
import type { BridgeClient, BridgeEvent } from '@/notebooks/bridgeClient';
import { applyOpsToCells, createBridgeSync, diffToOps, ingestLocal, type BridgeSync } from './bridgeSync';
import { cellsOf, insertCellAfter, seedDoc, setCellSource, type CellView } from './model';
import type { CollabPeer } from './provider';

const FILE = 'notebook-1.ipynb';

// ---- a fake notebook page: JupyterLab's shared model, as far as the adapter uses it -------------

class FakeCell {
  constructor(
    public id: string,
    public cell_type: string,
    public src: string,
    private onChange: () => void,
  ) {}
  getId() {
    return this.id;
  }
  getSource() {
    return this.src;
  }
  setSource(s: string) {
    this.src = s;
    this.onChange();
  }
  updateSource(start: number, end: number, text: string) {
    this.src = this.src.slice(0, start) + text + this.src.slice(end);
    this.onChange();
  }
}

class FakeModel {
  list: FakeCell[] = [];
  handlers = new Set<() => void>();
  changed = {
    connect: (h: () => void) => this.handlers.add(h),
    disconnect: (h: () => void) => this.handlers.delete(h),
  };
  fire = () => this.handlers.forEach((h) => h());
  get cells() {
    return this.list;
  }
  insertCell(i: number, c: { cell_type: string; source: string; id: string }) {
    this.list.splice(i, 0, new FakeCell(c.id, c.cell_type, c.source, this.fire));
    this.fire();
  }
  deleteCell(i: number) {
    this.list.splice(i, 1);
    this.fire();
  }
  moveCell(from: number, to: number) {
    const [c] = this.list.splice(from, 1);
    this.list.splice(to, 0, c);
    this.fire();
  }
  /** What a person typing does. */
  type(id: string, src: string) {
    this.list.find((c) => c.id === id)!.setSource(src);
  }
  texts() {
    return this.list.map((c) => c.src);
  }
}

function fakePage(cells: { id: string; src: string }[]) {
  const model = new FakeModel();
  for (const c of cells) model.list.push(new FakeCell(c.id, 'code', c.src, model.fire));
  const listeners = new Set<(e: BridgeEvent) => void>();
  const marks: unknown[] = [];
  const adapter = createCollabAdapter({
    open: () => ({
      model,
      widget: {
        content: {
          widgets: model.list.map((c) => ({
            model: { sharedModel: { getId: () => c.id } },
            node: {
              style: { setProperty: () => undefined, removeProperty: () => undefined },
              setAttribute: (_k: string, v: string) => marks.push([c.id, v]),
              removeAttribute: () => undefined,
              hasAttribute: () => false,
            },
          })),
          activeCell: null,
        },
      },
    }),
    emit: (type: string, fields: object) => listeners.forEach((fn) => fn({ type, ...fields } as BridgeEvent)),
    debounceMs: 5,
    cursorMs: 1_000_000,
    document: undefined,
  });
  const client = {
    cellsRead: async (f: string) => adapter.read(f),
    cellsApply: async (f: string, ops: unknown[]) => adapter.apply(f, ops),
    cellsWatch: async (f: string, on: boolean) => void adapter.watch(f, on),
    cellsMark: async (f: string, m: unknown[]) => void adapter.mark(f, m),
    onEvent: (fn: (e: BridgeEvent) => void) => {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  } as unknown as BridgeClient;
  return { model, client, marks, adapter };
}

function link(a: Y.Doc, b: Y.Doc) {
  a.on('update', (u: Uint8Array, o: unknown) => o !== 'net' && Y.applyUpdate(b, u, 'net'));
  b.on('update', (u: Uint8Array, o: unknown) => o !== 'net' && Y.applyUpdate(a, u, 'net'));
}

const NB = {
  nbformat: 4,
  nbformat_minor: 5,
  metadata: {},
  cells: [
    { id: 'c1', cell_type: 'code', source: 'alpha beta gamma' },
    { id: 'c2', cell_type: 'code', source: 'second' },
  ],
};

const syncs: BridgeSync[] = [];
afterEach(() => {
  for (const s of syncs.splice(0)) s.stop();
});

async function pair() {
  const docA = new Y.Doc();
  const docB = new Y.Doc();
  seedDoc(docA, NB);
  Y.applyUpdate(docB, Y.encodeStateAsUpdate(docA), 'net');
  link(docA, docB);
  const mk = async (doc: Y.Doc) => {
    const page = fakePage([
      { id: 'c1', src: 'alpha beta gamma' },
      { id: 'c2', src: 'second' },
    ]);
    const sync = createBridgeSync({
      client: page.client,
      file: () => FILE,
      doc: () => doc,
      canWrite: () => true,
      onCursor: () => undefined,
      debounceMs: 5,
      resyncMs: 20,
    });
    syncs.push(sync);
    await sync.start();
    return { page, sync, doc };
  };
  return { a: await mk(docA), b: await mk(docB) };
}

describe('diffToOps / applyOpsToCells', () => {
  const cell = (id: string, source: string, type: CellView['type'] = 'code'): CellView => ({ id, type, source });

  it('describes inserts, deletes, moves, retypes and text changes, and replays to the same cells', () => {
    const from = [cell('a', 'one'), cell('b', 'two'), cell('c', 'three')];
    const to = [cell('c', 'three!'), cell('n', 'new', 'markdown'), cell('a', 'one', 'raw')];
    const ops = diffToOps(from, to);
    expect(ops.map((o) => o.op)).toEqual(expect.arrayContaining(['delete', 'move', 'insert', 'type', 'splice']));
    expect(applyOpsToCells(from, ops, [])).toEqual(to);
  });

  it('is empty when nothing changed and skips failed operations when replaying', () => {
    const cells = [cell('a', 'x'), cell('b', 'y')];
    expect(diffToOps(cells, cells)).toEqual([]);
    const ops = diffToOps(cells, [cell('a', 'X'), cell('b', 'Y')]);
    expect(applyOpsToCells(cells, ops, [0])).toEqual([cell('a', 'x'), cell('b', 'Y')]);
  });

  it('replays random edits exactly', () => {
    let seed = 3;
    const rnd = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
    for (let n = 0; n < 100; n++) {
      const ids = ['a', 'b', 'c', 'd', 'e'];
      const pick = () => ids.filter(() => rnd() < 0.6).sort(() => rnd() - 0.5);
      const mk = (list: string[]) => list.map((id) => cell(id, 'x'.repeat(Math.floor(rnd() * 5)) + id));
      const from = mk(pick());
      const to = mk(pick());
      expect(applyOpsToCells(from, diffToOps(from, to), [])).toEqual(to);
    }
  });
});

describe('ingestLocal', () => {
  it('moves a typed change past text that arrived meanwhile', () => {
    const doc = new Y.Doc();
    seedDoc(doc, NB);
    const mirror = cellsOf(doc);
    setCellSource(doc, 'c1', 'ALPHA beta gamma'); // somebody else, already in the document
    const local = mirror.map((c) => (c.id === 'c1' ? { ...c, source: 'alpha beta gamma!' } : c));
    ingestLocal(doc, mirror, local);
    expect(cellsOf(doc)[0].source).toBe('ALPHA beta gamma!');
  });

  it('adds cells the page added after the previous one and removes the ones it removed', () => {
    const doc = new Y.Doc();
    seedDoc(doc, NB);
    const mirror = cellsOf(doc);
    ingestLocal(doc, mirror, [mirror[0], { id: 'p', type: 'code', source: 'page' }]);
    expect(cellsOf(doc).map((c) => c.id)).toEqual(['c1', 'p']);
  });

  it('keeps a cell another person added that the page has not seen yet', () => {
    const doc = new Y.Doc();
    seedDoc(doc, NB);
    const mirror = cellsOf(doc);
    insertCellAfter(doc, 'c1', { id: 'theirs', type: 'code', source: 't' });
    ingestLocal(doc, mirror, mirror.map((c) => (c.id === 'c2' ? { ...c, source: 'second!' } : c)));
    expect(cellsOf(doc).map((c) => c.id)).toEqual(['c1', 'theirs', 'c2']);
    expect(cellsOf(doc)[2].source).toBe('second!');
  });
});

describe('two browser notebooks sharing one document', () => {
  it('shows one person\'s typing on the other\'s page', async () => {
    const { a, b } = await pair();
    a.page.model.type('c1', 'alpha beta gamma delta');
    await vi.waitFor(() => expect(b.page.model.texts()).toEqual(['alpha beta gamma delta', 'second']));
    expect(cellsOf(a.doc)).toEqual(cellsOf(b.doc));
  });

  it('merges typing in the same cell at different places', async () => {
    const { a, b } = await pair();
    a.page.model.type('c1', 'ALPHA beta gamma');
    b.page.model.type('c1', 'alpha beta gamma!');
    await vi.waitFor(() => {
      expect(a.page.model.texts()[0]).toBe('ALPHA beta gamma!');
      expect(b.page.model.texts()[0]).toBe('ALPHA beta gamma!');
    });
  });

  it('never overwrites what a person typed while another change was on its way', async () => {
    const { a, b } = await pair();
    a.page.model.type('c2', 'second (from a)');
    // b's page changes the same cell before a's change reaches it
    b.page.model.type('c2', 'b says second');
    await vi.waitFor(() => {
      expect(cellsOf(a.doc)).toEqual(cellsOf(b.doc));
      expect(a.page.model.texts()).toEqual(b.page.model.texts());
    });
    const final = a.page.model.texts()[1];
    expect(final).toContain('b says');
    expect(final).toContain('(from a)');
  });

  it('carries added, moved and deleted cells', async () => {
    const { a, b } = await pair();
    a.page.model.insertCell(1, { cell_type: 'markdown', source: 'inserted', id: 'm1' });
    await vi.waitFor(() => expect(b.page.model.list.map((c) => c.id)).toEqual(['c1', 'm1', 'c2']));
    b.page.model.moveCell(2, 0);
    await vi.waitFor(() => expect(a.page.model.list.map((c) => c.id)).toEqual(['c2', 'c1', 'm1']));
    a.page.model.deleteCell(1);
    await vi.waitFor(() => expect(b.page.model.list.map((c) => c.id)).toEqual(['c2', 'm1']));
    expect(cellsOf(a.doc).map((c) => c.id)).toEqual(['c2', 'm1']);
  });

  it('ignores the page\'s own edits for a viewer but still shows the others\' work', async () => {
    const docA = new Y.Doc();
    const docB = new Y.Doc();
    seedDoc(docA, NB);
    Y.applyUpdate(docB, Y.encodeStateAsUpdate(docA), 'net');
    link(docA, docB);
    const viewerPage = fakePage([
      { id: 'c1', src: 'alpha beta gamma' },
      { id: 'c2', src: 'second' },
    ]);
    const sync = createBridgeSync({
      client: viewerPage.client,
      file: () => FILE,
      doc: () => docB,
      canWrite: () => false,
      onCursor: () => undefined,
      debounceMs: 5,
      resyncMs: 20,
    });
    syncs.push(sync);
    await sync.start();
    viewerPage.model.type('c2', 'viewer typing');
    await new Promise((r) => setTimeout(r, 40));
    expect(cellsOf(docA)[1].source).toBe('second');
  });

  it('waits for the shared copy before changing the page of someone who joins', async () => {
    const empty = new Y.Doc();
    const page = fakePage([{ id: 'mine', src: 'my local notebook' }]);
    const sync = createBridgeSync({
      client: page.client,
      file: () => FILE,
      doc: () => empty,
      canWrite: () => true,
      onCursor: () => undefined,
      debounceMs: 5,
    });
    syncs.push(sync);
    await sync.start();
    await new Promise((r) => setTimeout(r, 30));
    expect(page.model.texts()).toEqual(['my local notebook']);
    seedDoc(empty, NB); // the server's copy arrives
    await vi.waitFor(() => expect(page.model.texts()).toEqual(['alpha beta gamma', 'second']));
  });

  it('marks the cells other people are in', async () => {
    const { a } = await pair();
    const peers: CollabPeer[] = [
      { conn: 'x', user: { id: 'u', name: 'Ana' }, color: '#112233', role: 'editor', p: { cell: 'c2' } },
    ];
    a.sync.setPeers(peers);
    await vi.waitFor(() => expect(a.page.marks).toContainEqual(['c2', 'Ana']));
  });
});
