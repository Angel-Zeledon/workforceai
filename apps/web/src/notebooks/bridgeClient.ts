/**
 * App-side half of the notebook bridge.
 *
 * The notebook page is untrusted code on another origin. This client only
 * accepts a message when it comes from the iframe we created
 * (`event.source === frame`) AND from the configured notebook origin, only
 * answers requests we sent (matched by id), and validates every payload before
 * the app uses it. Nothing the notebook sends is ever executed or rendered.
 */

import { isEnvelope, makeMessage, utf8Length } from '../../notebook-bridge/protocol.js';

export type BridgeErrorCode =
  | 'timeout'
  | 'disposed'
  | 'bad_path'
  | 'bad_name'
  | 'bad_notebook'
  | 'too_large'
  | 'kernel_unavailable'
  | 'collab_unavailable'
  | 'failed';

export class NotebookBridgeError extends Error {
  readonly code: BridgeErrorCode;
  /** For `too_large`: the notebook's size in UTF-8 bytes, when known. */
  readonly sizeBytes?: number;
  constructor(code: BridgeErrorCode, sizeBytes?: number) {
    super(code);
    this.name = 'NotebookBridgeError';
    this.code = code;
    this.sizeBytes = sizeBytes;
  }
}

interface Listener {
  addEventListener: (type: 'message', fn: (e: MessageEvent) => void) => void;
  removeEventListener: (type: 'message', fn: (e: MessageEvent) => void) => void;
}

export interface BridgeClientOptions {
  /** Exact origin of the notebook site (from the server settings). */
  origin: string;
  /** The iframe's window, read lazily (it changes when the frame reloads). */
  frame: () => Window | null;
  /** Where messages arrive; defaults to `window`. Injected in tests. */
  listenOn?: Listener;
  /** Called every time the notebook page announces it is ready. */
  onReady?: () => void;
  timeoutMs?: number;
  /** Largest notebook JSON accepted back from the page. */
  maxNotebookBytes: number;
}

interface Pending {
  resolve: (v: Record<string, unknown>) => void;
  reject: (e: NotebookBridgeError) => void;
  timer: ReturnType<typeof setTimeout>;
}

const KNOWN_ERRORS: readonly BridgeErrorCode[] = [
  'bad_path',
  'bad_name',
  'bad_notebook',
  'too_large',
  'kernel_unavailable',
  'collab_unavailable',
  'failed',
];

/** A cell as the notebook page reports it (live co-editing). */
export interface BridgeCell {
  id: string;
  type: 'code' | 'markdown' | 'raw';
  source: string;
}

/** One change for the notebook page to make; `splice` is skipped when the cell no longer reads `from`. */
export type CellOp =
  | { op: 'delete'; id: string }
  | { op: 'move'; id: string; index: number }
  | { op: 'type'; id: string; type: BridgeCell['type'] }
  | { op: 'insert'; index: number; cell: BridgeCell }
  | { op: 'splice'; id: string; from: string; start: number; end: number; text: string };

export type BridgeEvent =
  | { type: 'cells-changed'; file: string; cells: BridgeCell[] }
  | { type: 'cursor'; file: string; cursor: { cell: string; anchor?: number; head?: number } | null };

export interface BridgeClient {
  /** Notebook cells (live co-editing). */
  cellsRead: (file: string) => Promise<BridgeCell[]>;
  cellsApply: (file: string, ops: CellOp[]) => Promise<{ applied: number; skipped: number; failed: number[] }>;
  /** Start / stop the page's reports of changes and cursor. */
  cellsWatch: (file: string, on: boolean) => Promise<void>;
  cellsMark: (file: string, marks: { cell: string; color: string; name: string }[]) => Promise<void>;
  onEvent: (fn: (e: BridgeEvent) => void) => () => void;
  hello: () => Promise<void>;
  load: (path: string, content: string) => Promise<void>;
  /** The notebook as JSON text; rejects when the page returns anything but an ipynb. */
  exportNotebook: (path: string) => Promise<string>;
  addFile: (name: string, bytes: ArrayBuffer) => Promise<void>;
  dispose: () => void;
}

export function createBridgeClient(opts: BridgeClientOptions): BridgeClient {
  const listenOn: Listener = opts.listenOn ?? window;
  const timeoutMs = opts.timeoutMs ?? 30_000;
  const pending = new Map<string, Pending>();
  const eventListeners = new Set<(e: BridgeEvent) => void>();
  let counter = 0;
  let disposed = false;

  const onMessage = (event: MessageEvent) => {
    const frame = opts.frame();
    if (!frame || event.source !== frame || event.origin !== opts.origin) return;
    const data: unknown = event.data;
    if (!isEnvelope(data)) return;
    if (data.type === 'ready') {
      opts.onReady?.();
      return;
    }
    if (data.type === 'cells-changed' || data.type === 'cursor') {
      if (typeof data.file !== 'string') return;
      let ev: BridgeEvent;
      if (data.type === 'cells-changed') {
        const cells = validCells(data.cells);
        if (!cells) return;
        ev = { type: 'cells-changed', file: data.file, cells };
      } else {
        ev = { type: 'cursor', file: data.file, cursor: validCursor(data.cursor) };
      }
      for (const fn of eventListeners) fn(ev);
      return;
    }
    if (data.type !== 'result' || typeof data.id !== 'string') return;
    const p = pending.get(data.id);
    if (!p) return;
    pending.delete(data.id);
    clearTimeout(p.timer);
    if (data.ok === true) {
      p.resolve(data);
    } else {
      const code = KNOWN_ERRORS.find((c) => c === data.error) ?? 'failed';
      p.reject(new NotebookBridgeError(code));
    }
  };
  listenOn.addEventListener('message', onMessage);

  function request(
    type: string,
    fields: Record<string, unknown> = {},
  ): Promise<Record<string, unknown>> {
    const frame = opts.frame();
    if (disposed || !frame) return Promise.reject(new NotebookBridgeError('disposed'));
    const id = `r${++counter}`;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new NotebookBridgeError('timeout'));
      }, timeoutMs);
      pending.set(id, { resolve, reject, timer });
      frame.postMessage(makeMessage(type, { ...fields, id }), opts.origin);
    });
  }

  return {
    cellsRead: async (file) => {
      const res = await request('cells-read', { file });
      const cells = validCells(res.cells);
      if (!cells) throw new NotebookBridgeError('bad_notebook');
      return cells;
    },
    cellsApply: async (file, ops) => {
      const res = await request('cells-apply', { file, ops });
      return {
        applied: typeof res.applied === 'number' ? res.applied : 0,
        skipped: typeof res.skipped === 'number' ? res.skipped : 0,
        failed: Array.isArray(res.failed) ? res.failed.filter((n): n is number => Number.isInteger(n)) : [],
      };
    },
    cellsWatch: async (file, on) => {
      await request('cells-watch', { file, on });
    },
    cellsMark: async (file, marks) => {
      await request('cells-mark', { file, marks });
    },
    onEvent: (fn) => {
      eventListeners.add(fn);
      return () => eventListeners.delete(fn);
    },
    hello: async () => {
      await request('hello');
    },
    load: async (path, content) => {
      await request('load', { file: path, content });
    },
    exportNotebook: async (path) => {
      const res = await request('export', { file: path });
      const text = res.content;
      if (typeof text !== 'string') throw new NotebookBridgeError('bad_notebook');
      const size = utf8Length(text);
      if (size > opts.maxNotebookBytes) throw new NotebookBridgeError('too_large', size);
      let parsed: unknown;
      try {
        parsed = JSON.parse(text);
      } catch {
        throw new NotebookBridgeError('bad_notebook');
      }
      const nb = parsed as { cells?: unknown; nbformat?: unknown } | null;
      if (!nb || typeof nb !== 'object' || !Array.isArray(nb.cells) || typeof nb.nbformat !== 'number') {
        throw new NotebookBridgeError('bad_notebook');
      }
      return text;
    },
    addFile: async (name, bytes) => {
      await request('add-file', { name, bytes });
    },
    dispose: () => {
      disposed = true;
      listenOn.removeEventListener('message', onMessage);
      eventListeners.clear();
      for (const p of pending.values()) {
        clearTimeout(p.timer);
        p.reject(new NotebookBridgeError('disposed'));
      }
      pending.clear();
    },
  };
}

const MAX_PAGE_CELLS = 5000;

/** Cells from the page, validated: a hostile notebook page must not be able to hand us anything else. */
function validCells(v: unknown): BridgeCell[] | null {
  if (!Array.isArray(v) || v.length > MAX_PAGE_CELLS) return null;
  const out: BridgeCell[] = [];
  const seen = new Set<string>();
  for (const c of v) {
    const o = c as Partial<BridgeCell> | null;
    if (!o || typeof o.id !== 'string' || !o.id || o.id.length > 64 || seen.has(o.id)) return null;
    if (o.type !== 'code' && o.type !== 'markdown' && o.type !== 'raw') return null;
    if (typeof o.source !== 'string') return null;
    seen.add(o.id);
    out.push({ id: o.id, type: o.type, source: o.source });
  }
  return out;
}

function validCursor(v: unknown): { cell: string; anchor?: number; head?: number } | null {
  const o = v as { cell?: unknown; anchor?: unknown; head?: unknown } | null;
  if (!o || typeof o.cell !== 'string' || o.cell.length > 64) return null;
  const int = (x: unknown) => (typeof x === 'number' && Number.isInteger(x) && x >= 0 && x < 10_000_000 ? x : undefined);
  return { cell: o.cell, anchor: int(o.anchor), head: int(o.head) };
}
