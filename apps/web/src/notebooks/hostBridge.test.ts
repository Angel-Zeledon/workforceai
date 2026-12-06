import { describe, expect, it, vi } from 'vitest';
import { createHostBridge } from '../../notebook-bridge/bridge.js';
import { NS, VERSION } from '../../notebook-bridge/protocol.js';

const APP = 'https://app.test';

type Handler = (e: unknown) => void;

function setup() {
  let handler: Handler | null = null;
  const win = {
    addEventListener: (_t: string, f: unknown) => {
      handler = f as Handler;
    },
    removeEventListener: () => {
      handler = null;
    },
  };
  const parent = { postMessage: vi.fn() };
  const files = new Map<string, unknown>([['old-secret.csv', 1]]);
  const contents = {
    get: vi.fn(async (path: string) =>
      path === ''
        ? { content: [...files.keys()].map((p) => ({ path: p })) }
        : { content: files.get(path) },
    ),
    save: vi.fn(async (path: string, model: object) => {
      files.set(path, (model as { content: unknown }).content);
    }),
    delete: vi.fn(async (path: string) => {
      files.delete(path);
    }),
  };
  const runCommand = vi.fn(async () => undefined);
  const bridge = createHostBridge({ win, parent, appOrigin: APP, contents, runCommand });
  bridge.start();
  const send = async (data: unknown, source: unknown = parent, origin = APP) => {
    handler?.({ source, origin, data });
    await new Promise((r) => setTimeout(r, 0));
  };
  const msg = (type: string, fields: object = {}) => ({ ns: NS, v: VERSION, type, id: 'a1', ...fields });
  return { parent, contents, files, runCommand, send, msg, bridge, getHandler: () => handler };
}

const NB = JSON.stringify({ cells: [], nbformat: 4, metadata: {} });

describe('notebook host bridge', () => {
  it('accepts a notebook under a fresh name on every load', async () => {
    const t = setup();
    await t.send(t.msg('load', { file: 'notebook.ipynb', content: NB }));
    await t.send(t.msg('load', { file: 'notebook-2.ipynb', content: NB }));
    expect([...t.files.keys()]).toEqual(['notebook-2.ipynb']);
    expect(t.runCommand).toHaveBeenCalledWith('docmanager:open', { path: 'notebook-2.ipynb' });
  });

  function bridgeWith(extra: object) {
    const t = setup();
    let handler = null as Handler | null;
    const parent = { postMessage: vi.fn() };
    createHostBridge({
      win: {
        addEventListener: (_t: string, f: unknown) => {
          handler = f as Handler;
        },
        removeEventListener: () => undefined,
      },
      parent,
      appOrigin: APP,
      contents: t.contents,
      runCommand: t.runCommand,
      ...extra,
    }).start();
    parent.postMessage.mockClear();
    const send = async (type: string, fields: object) => {
      handler?.({ source: parent, origin: APP, data: t.msg(type, fields) });
      await new Promise((r) => setTimeout(r, 0));
    };
    return { t, parent, send };
  }

  it('also writes an added file into the kernel when there is no service worker', async () => {
    const writeKernelFile = vi.fn(async () => undefined);
    const { t, parent, send } = bridgeWith({ needsKernelWrite: () => true, writeKernelFile });
    await send('add-file', { name: 'd.csv', bytes: new Uint8Array([97, 44, 98]).buffer });
    expect(t.contents.save).toHaveBeenCalledWith('d.csv', expect.objectContaining({ format: 'base64' }));
    expect(writeKernelFile).toHaveBeenCalledWith('d.csv', 'YSxi');
    expect(parent.postMessage).toHaveBeenCalledWith(expect.objectContaining({ ok: true, name: 'd.csv' }), APP);
  });

  it('answers kernel_unavailable when the kernel cannot take the file', async () => {
    const { parent, send } = bridgeWith({
      needsKernelWrite: () => true,
      writeKernelFile: vi.fn(async () => {
        throw new Error('no kernel');
      }),
    });
    await send('add-file', { name: 'd.csv', bytes: new ArrayBuffer(3) });
    expect(parent.postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ ok: false, error: 'kernel_unavailable' }),
      APP,
    );
  });

  it('leaves the kernel alone when the service worker syncs the drive', async () => {
    const writeKernelFile = vi.fn(async () => undefined);
    const { send } = bridgeWith({ needsKernelWrite: () => false, writeKernelFile });
    await send('add-file', { name: 'd.csv', bytes: new ArrayBuffer(3) });
    expect(writeKernelFile).not.toHaveBeenCalled();
  });

  it('discards the open documents before it loads the next notebook', async () => {
    const order: string[] = [];
    let handler = null as Handler | null;
    const parent = { postMessage: vi.fn() };
    const t = setup();
    createHostBridge({
      win: {
        addEventListener: (_t: string, f: unknown) => {
          handler = f as Handler;
        },
        removeEventListener: () => undefined,
      },
      parent,
      appOrigin: APP,
      contents: {
        get: async () => ({ content: [] }),
        save: async () => {
          order.push('save');
        },
        delete: async () => undefined,
      },
      runCommand: async (c: string) => {
        if (c === 'docmanager:open') order.push('open');
      },
      discardDocuments: async () => {
        order.push('discard');
      },
    }).start();
    handler?.({ source: parent, origin: APP, data: t.msg('load', { file: 'notebook-2.ipynb', content: NB }) });
    await new Promise((r) => setTimeout(r, 0));
    expect(order).toEqual(['discard', 'save', 'open']);
  });

  it('exports the open document model without saving it', async () => {
    const t = setup();
    let handler = null as Handler | null;
    const parent = { postMessage: vi.fn() };
    createHostBridge({
      win: {
        addEventListener: (_t: string, f: unknown) => {
          handler = f as Handler;
        },
        removeEventListener: () => undefined,
      },
      parent,
      appOrigin: APP,
      contents: t.contents,
      runCommand: t.runCommand,
      readNotebook: () => ({ cells: [1], nbformat: 4 }),
    }).start();
    parent.postMessage.mockClear();
    handler?.({ source: parent, origin: APP, data: t.msg('export', { file: 'a.ipynb' }) });
    await new Promise((r) => setTimeout(r, 0));
    expect(parent.postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ ok: true, content: '{"cells":[1],"nbformat":4}' }),
      APP,
    );
    expect(t.runCommand).not.toHaveBeenCalledWith('docmanager:save');
  });

  it('sizes a notebook in UTF-8 bytes', async () => {
    const t = setup();
    t.parent.postMessage.mockClear();
    // 33M characters (under 64M by .length) but 66 MB of UTF-8.
    await t.send(t.msg('load', { file: 'a.ipynb', content: 'é'.repeat(33 * 1024 * 1024) }));
    expect(t.parent.postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ ok: false, error: 'too_large' }),
      APP,
    );
    expect(t.contents.save).not.toHaveBeenCalled();
  });

  it('announces itself to the app origin only', () => {
    const { parent } = setup();
    expect(parent.postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ ns: NS, type: 'ready' }),
      APP,
    );
  });

  it('refuses a wildcard or null origin', () => {
    for (const bad of ['*', 'null', '']) {
      expect(() =>
        createHostBridge({
          win: { addEventListener: () => undefined, removeEventListener: () => undefined },
          parent: null,
          appOrigin: bad,
          contents: { get: vi.fn(), save: vi.fn(), delete: vi.fn() },
          runCommand: vi.fn(),
        }),
      ).toThrow();
    }
  });

  it('ignores a message from the wrong origin', async () => {
    const t = setup();
    t.parent.postMessage.mockClear();
    await t.send(t.msg('load', { file: 'a.ipynb', content: NB }), t.parent, 'https://evil.test');
    expect(t.contents.save).not.toHaveBeenCalled();
    expect(t.parent.postMessage).not.toHaveBeenCalled();
  });

  it('ignores a message from another window, even on the right origin', async () => {
    const t = setup();
    t.parent.postMessage.mockClear();
    await t.send(t.msg('load', { file: 'a.ipynb', content: NB }), { postMessage: vi.fn() });
    expect(t.contents.save).not.toHaveBeenCalled();
    expect(t.parent.postMessage).not.toHaveBeenCalled();
  });

  it('ignores foreign, unversioned and unknown messages', async () => {
    const t = setup();
    t.parent.postMessage.mockClear();
    await t.send('hello');
    await t.send(null);
    await t.send({ ns: 'other', v: 1, type: 'load', id: 'x' });
    await t.send({ ns: NS, v: 1, type: 'load', id: 'x' }); // an older protocol version
    await t.send(t.msg('format-disk'));
    await t.send(t.msg('hello', { id: undefined }));
    await t.send(t.msg('hello', { id: 'x'.repeat(65) }));
    expect(t.parent.postMessage).not.toHaveBeenCalled();
  });

  it('answers hello', async () => {
    const t = setup();
    t.parent.postMessage.mockClear();
    await t.send(t.msg('hello'));
    expect(t.parent.postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ type: 'result', id: 'a1', ok: true }),
      APP,
    );
  });

  it('load wipes the drive, writes the notebook and opens it', async () => {
    const t = setup();
    await t.send(t.msg('load', { file: 'a.ipynb', content: NB }));
    expect(t.files.has('old-secret.csv')).toBe(false);
    expect(t.files.has('a.ipynb')).toBe(true);
    expect(t.runCommand).toHaveBeenCalledWith('docmanager:open', { path: 'a.ipynb' });
  });

  it.each([
    ['../a.ipynb', NB, 'bad_path'],
    ['dir/a.ipynb', NB, 'bad_path'],
    ['a.txt', NB, 'bad_path'],
    ['a.ipynb', 'not json', 'bad_notebook'],
    ['a.ipynb', '{"cells": 3}', 'bad_notebook'],
  ])('load rejects %s / %s', async (path, content, error) => {
    const t = setup();
    t.parent.postMessage.mockClear();
    await t.send(t.msg('load', { file: path, content }));
    expect(t.parent.postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ ok: false, error }),
      APP,
    );
    expect(t.files.has('old-secret.csv')).toBe(true);
  });

  it('export saves the open notebook first, then returns the drive copy', async () => {
    const t = setup();
    t.files.set('a.ipynb', { cells: [], nbformat: 4 });
    t.parent.postMessage.mockClear();
    await t.send(t.msg('export', { file: 'a.ipynb' }));
    expect(t.runCommand).toHaveBeenCalledWith('docmanager:save');
    const reply = t.parent.postMessage.mock.calls[0][0];
    expect(reply.ok).toBe(true);
    expect(JSON.parse(reply.content).nbformat).toBe(4);
  });

  it('add-file stores bytes under a plain name only', async () => {
    const t = setup();
    await t.send(t.msg('add-file', { name: 'data.csv', bytes: new TextEncoder().encode('a,b').buffer }));
    expect(t.contents.save).toHaveBeenCalledWith(
      'data.csv',
      expect.objectContaining({ type: 'file', format: 'base64', content: btoa('a,b') }),
    );
    t.contents.save.mockClear();
    for (const name of ['../x.csv', 'a/b.csv', '.hidden', 'a..b/../c']) {
      await t.send(t.msg('add-file', { name, bytes: new ArrayBuffer(1) }));
    }
    await t.send(t.msg('add-file', { name: 'ok.csv', bytes: 'not a buffer' }));
    expect(t.contents.save).not.toHaveBeenCalled();
  });

  it('stop detaches the listener', () => {
    const t = setup();
    t.bridge.stop();
    expect(t.getHandler()).toBeNull();
  });
});
