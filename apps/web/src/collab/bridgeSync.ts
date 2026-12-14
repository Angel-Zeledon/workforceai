/**
 * Keeps the notebook inside the JupyterLite page and the shared Yjs document in step.
 *
 * The page edits its own copy. `mirror` is the cells the page is believed to hold. Two directions:
 *
 *  - page -> document: the page reports its cells; the difference to `mirror` (what this person
 *    did) is written into the document at the right place, even when other people's edits arrived
 *    meanwhile (a text change is moved past them with `rebaseSplice`). People's edits merge
 *    exactly through Yjs; only this person's own page racing an incoming edit inside one short
 *    window uses the approximation.
 *  - document -> page: the difference between `mirror` and the document goes to the page as cell
 *    operations. A text operation carries the text it expects (`from`); if the page changed that
 *    cell in the meantime, the operation is skipped, `mirror` keeps the old text, and the page's
 *    own report then brings that edit into the document before the rest is pushed again. Nothing
 *    the person typed is overwritten.
 */
import * as Y from 'yjs';
import type { BridgeClient, BridgeCell, CellOp } from '@/notebooks/bridgeClient';
import {
  cellsOf,
  deleteCell,
  findCell,
  insertCellAfter,
  isSeeded,
  moveCellAfter,
  ORIGIN,
  setCellType,
  type CellView,
} from './model';
import { diffText, rebaseSplice } from './textdiff';
import type { CollabPeer, Presence } from './provider';

/** The operations that turn `from` into `to`. */
export function diffToOps(from: CellView[], to: CellView[]): CellOp[] {
  const ops: CellOp[] = [];
  let work = from.map((c) => ({ ...c }));
  const toIds = new Set(to.map((c) => c.id));
  for (const c of from) {
    if (!toIds.has(c.id)) {
      ops.push({ op: 'delete', id: c.id });
      work = work.filter((w) => w.id !== c.id);
    }
  }
  for (let i = 0; i < to.length; i++) {
    const t = to[i];
    if (work[i]?.id !== t.id) {
      const j = work.findIndex((x) => x.id === t.id);
      if (j >= 0) {
        ops.push({ op: 'move', id: t.id, index: i });
        const [m] = work.splice(j, 1);
        work.splice(i, 0, m);
      } else {
        ops.push({ op: 'insert', index: i, cell: { ...t } });
        work.splice(i, 0, { ...t });
        continue;
      }
    }
    const cur = work[i];
    if (cur.type !== t.type) {
      ops.push({ op: 'type', id: t.id, type: t.type });
      cur.type = t.type;
    }
    const d = diffText(cur.source, t.source);
    if (d) {
      ops.push({ op: 'splice', id: t.id, from: cur.source, start: d.start, end: d.end, text: d.text });
      cur.source = t.source;
    }
  }
  return ops;
}

/** What the page holds after it applied `ops` except those at `failed` positions. */
export function applyOpsToCells(cells: CellView[], ops: CellOp[], failed: readonly number[]): CellView[] {
  const skip = new Set(failed);
  const out = cells.map((c) => ({ ...c }));
  ops.forEach((op, n) => {
    if (skip.has(n)) return;
    const i = op.op === 'insert' ? -1 : out.findIndex((c) => c.id === op.id);
    switch (op.op) {
      case 'insert':
        out.splice(Math.min(op.index, out.length), 0, { ...op.cell });
        break;
      case 'delete':
        if (i >= 0) out.splice(i, 1);
        break;
      case 'move':
        if (i >= 0) {
          const [m] = out.splice(i, 1);
          out.splice(Math.min(op.index, out.length), 0, m);
        }
        break;
      case 'type':
        if (i >= 0) out[i].type = op.type;
        break;
      case 'splice':
        if (i >= 0) out[i].source = op.from.slice(0, op.start) + op.text + op.from.slice(op.end);
        break;
    }
  });
  return out;
}

/** Write what the person changed on the page (`mirror` -> `local`) into the document. */
export function ingestLocal(doc: Y.Doc, mirror: CellView[], local: CellView[]): void {
  const inMirror = new Map(mirror.map((c) => [c.id, c]));
  const inLocal = new Set(local.map((c) => c.id));
  doc.transact(() => {
    for (const c of mirror) if (!inLocal.has(c.id)) deleteCell(doc, c.id, ORIGIN.bridge);
    let prev: string | null = null;
    for (const c of local) {
      const base = inMirror.get(c.id);
      const hit = findCell(doc, c.id);
      if (!base) {
        if (!hit) insertCellAfter(doc, prev, c, ORIGIN.bridge);
      } else if (hit) {
        if (base.type !== c.type) setCellType(doc, c.id, c.type, ORIGIN.bridge);
        const t = hit.map.get('source') as Y.Text;
        const mine = diffText(base.source, c.source);
        if (mine) {
          const cur = t.toString();
          const theirs = cur === base.source ? null : diffText(base.source, cur);
          const sp = theirs ? rebaseSplice(mine, theirs) : mine;
          const start = Math.min(sp.start, cur.length);
          const end = Math.min(Math.max(sp.end, start), cur.length);
          if (end > start) t.delete(start, end - start);
          if (sp.text) t.insert(start, sp.text);
        }
      }
      prev = c.id;
    }
    // Order: make the cells this page has appear in the page's order.
    const order = local.map((c) => c.id);
    for (let i = 0; i < order.length; i++) {
      const ids = cellsOf(doc)
        .map((c) => c.id)
        .filter((id) => inLocal.has(id));
      if (ids[i] === order[i]) continue;
      moveCellAfter(doc, order[i], i === 0 ? null : order[i - 1], ORIGIN.bridge);
    }
  }, ORIGIN.bridge);
}

export interface BridgeSyncOptions {
  client: BridgeClient;
  /** Drive path of the open notebook (changes on every load). */
  file: () => string;
  doc: () => Y.Doc;
  /** False for a viewer: the page is kept equal to the shared document, so its own edits are put back. */
  canWrite: () => boolean;
  onCursor: (p: Presence | null) => void;
  debounceMs?: number;
  resyncMs?: number;
}

export interface BridgeSync {
  start: () => Promise<void>;
  /** The document was replaced (a reset): forget what is mirrored and begin again. */
  rebind: () => Promise<void>;
  setPeers: (peers: CollabPeer[]) => void;
  stop: () => void;
}

export function createBridgeSync(opts: BridgeSyncOptions): BridgeSync {
  let mirror: CellView[] = [];
  let stopped = false;
  let chain: Promise<void> = Promise.resolve();
  let pushTimer: ReturnType<typeof setTimeout> | null = null;
  let resyncTimer: ReturnType<typeof setTimeout> | null = null;
  let markTimer: ReturnType<typeof setTimeout> | null = null;
  let lastMarks = '';
  let peers: CollabPeer[] = [];
  let off: (() => void) | null = null;
  let docOff: (() => void) | null = null;
  const debounce = opts.debounceMs ?? 60;

  const queue = (fn: () => Promise<void>) => {
    chain = chain.then(() => (stopped ? undefined : fn())).catch(() => undefined);
    return chain;
  };

  const asCells = (cells: BridgeCell[]): CellView[] => cells.map((c) => ({ id: c.id, type: c.type, source: c.source }));

  async function push(): Promise<void> {
    // Nothing to mirror until the shared document has its content (a joiner waits for the server's copy).
    if (!isSeeded(opts.doc())) return;
    const target = cellsOf(opts.doc());
    const ops = diffToOps(mirror, target);
    if (!ops.length) return;
    const res = await opts.client.cellsApply(opts.file(), ops);
    mirror = applyOpsToCells(mirror, ops, res.failed);
    if (res.failed.length) {
      // The page changed those cells since: its own report will follow; ask for it if it does not.
      if (resyncTimer) clearTimeout(resyncTimer);
      resyncTimer = setTimeout(() => {
        void queue(async () => {
          const cells = asCells(await opts.client.cellsRead(opts.file()));
          if (opts.canWrite() && isSeeded(opts.doc())) ingestLocal(opts.doc(), mirror, cells);
          mirror = cells;
          await push();
        });
      }, opts.resyncMs ?? 600);
    }
  }

  const schedulePush = () => {
    if (pushTimer) clearTimeout(pushTimer);
    pushTimer = setTimeout(() => {
      pushTimer = null;
      void queue(push);
    }, debounce);
  };

  function bindDoc(): void {
    docOff?.();
    const doc = opts.doc();
    const h = (_u: Uint8Array, origin: unknown) => {
      if (origin !== ORIGIN.bridge) schedulePush();
    };
    doc.on('update', h);
    docOff = () => doc.off('update', h);
  }

  function marks(): void {
    if (markTimer) return;
    markTimer = setTimeout(() => {
      markTimer = null;
      const list = peers
        .filter((p) => p.p?.cell)
        .map((p) => ({ cell: p.p!.cell!, color: p.color, name: p.user.name }));
      const key = JSON.stringify(list);
      if (key === lastMarks) return;
      lastMarks = key;
      void opts.client.cellsMark(opts.file(), list).catch(() => undefined);
    }, 150);
  }

  return {
    async start() {
      stopped = false;
      bindDoc();
      const file = opts.file();
      await opts.client.cellsWatch(file, true);
      off = opts.client.onEvent((e) => {
        if (e.file !== opts.file()) return;
        if (e.type === 'cursor') {
          opts.onCursor(e.cursor ? { cell: e.cursor.cell, anchor: e.cursor.anchor, head: e.cursor.head } : null);
          return;
        }
        const cells = asCells(e.cells);
        void queue(async () => {
          // Before the document is seeded the page's cells are not shared yet: the seeder exports them.
          if (opts.canWrite() && isSeeded(opts.doc())) ingestLocal(opts.doc(), mirror, cells);
          mirror = cells;
          await push();
        });
      });
      await queue(async () => {
        mirror = asCells(await opts.client.cellsRead(file));
        await push();
      });
    },
    async rebind() {
      bindDoc();
      await queue(async () => {
        mirror = asCells(await opts.client.cellsRead(opts.file()));
        await push();
      });
    },
    setPeers(next) {
      peers = next;
      marks();
    },
    stop() {
      stopped = true;
      off?.();
      docOff?.();
      for (const t of [pushTimer, resyncTimer, markTimer]) if (t) clearTimeout(t);
      void opts.client.cellsWatch(opts.file(), false).catch(() => undefined);
      void opts.client.cellsMark(opts.file(), []).catch(() => undefined);
    },
  };
}
