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
  'failed',
];

export interface BridgeClient {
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
      for (const p of pending.values()) {
        clearTimeout(p.timer);
        p.reject(new NotebookBridgeError('disposed'));
      }
      pending.clear();
    },
  };
}
