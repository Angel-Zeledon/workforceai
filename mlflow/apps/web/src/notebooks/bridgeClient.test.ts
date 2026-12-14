import { afterEach, describe, expect, it, vi } from 'vitest';
import { createBridgeClient, NotebookBridgeError } from './bridgeClient';
import { NS, VERSION } from '../../notebook-bridge/protocol.js';

const ORIGIN = 'https://notebooks.test';

function setup(timeoutMs = 1000) {
  let handler: ((e: MessageEvent) => void) | null = null;
  const listenOn = {
    addEventListener: (_t: 'message', f: (e: MessageEvent) => void) => {
      handler = f;
    },
    removeEventListener: () => {
      handler = null;
    },
  };
  const frame = { postMessage: vi.fn() };
  const onReady = vi.fn();
  const client = createBridgeClient({
    origin: ORIGIN,
    frame: () => frame as unknown as Window,
    listenOn,
    onReady,
    timeoutMs,
    maxNotebookBytes: 1000,
  });
  const deliver = (data: unknown, source: unknown = frame, origin = ORIGIN) =>
    handler?.({ source, origin, data } as unknown as MessageEvent);
  const result = (fields: object) => ({ ns: NS, v: VERSION, type: 'result', ...fields });
  const lastId = () => frame.postMessage.mock.calls.at(-1)?.[0].id as string;
  return { client, frame, deliver, result, lastId, onReady, getHandler: () => handler };
}

afterEach(() => vi.useRealTimers());

describe('bridge client', () => {
  it('posts to the notebook origin only and resolves on its result', async () => {
    const t = setup();
    const p = t.client.load('a.ipynb', '{}');
    expect(t.frame.postMessage).toHaveBeenCalledWith(
      expect.objectContaining({ ns: NS, type: 'load', file: 'a.ipynb' }),
      ORIGIN,
    );
    t.deliver(t.result({ id: t.lastId(), ok: true }));
    await expect(p).resolves.toBeUndefined();
  });

  it('never puts a `path` field on a request (the Comlink listener in the JupyterLite page throws on it)', () => {
    const t = setup();
    void t.client.load('a.ipynb', '{}').catch(() => undefined);
    void t.client.exportNotebook('a.ipynb').catch(() => undefined);
    void t.client.addFile('d.csv', new ArrayBuffer(1)).catch(() => undefined);
    void t.client.hello().catch(() => undefined);
    for (const [msg] of t.frame.postMessage.mock.calls) {
      expect(msg).not.toHaveProperty('path');
      expect(msg).not.toHaveProperty('argumentList');
    }
    expect(t.frame.postMessage).toHaveBeenCalledTimes(4);
  });

  it('ignores results from another origin or another window', async () => {
    vi.useFakeTimers();
    const t = setup(500);
    const p = t.client.hello();
    const caught = p.catch((e: unknown) => e);
    t.deliver(t.result({ id: t.lastId(), ok: true }), t.frame, 'https://evil.test');
    t.deliver(t.result({ id: t.lastId(), ok: true }), { postMessage: vi.fn() });
    await vi.advanceTimersByTimeAsync(600);
    expect(await caught).toMatchObject({ code: 'timeout' });
  });

  it('ignores results whose id we never sent', async () => {
    vi.useFakeTimers();
    const t = setup(500);
    const caught = t.client.hello().catch((e: unknown) => e);
    t.deliver(t.result({ id: 'zzz', ok: true }));
    await vi.advanceTimersByTimeAsync(600);
    expect(await caught).toBeInstanceOf(NotebookBridgeError);
  });

  it('maps a failure to a known code and unknown ones to "failed"', async () => {
    const t = setup();
    const a = t.client.load('a.ipynb', '{}');
    t.deliver(t.result({ id: t.lastId(), ok: false, error: 'too_large' }));
    await expect(a).rejects.toMatchObject({ code: 'too_large' });
    const b = t.client.hello();
    t.deliver(t.result({ id: t.lastId(), ok: false, error: '<script>' }));
    await expect(b).rejects.toMatchObject({ code: 'failed' });
  });

  it('only accepts an ipynb-shaped, bounded notebook back', async () => {
    const t = setup();
    const ok = t.client.exportNotebook('a.ipynb');
    t.deliver(t.result({ id: t.lastId(), ok: true, content: '{"cells":[],"nbformat":4}' }));
    await expect(ok).resolves.toContain('nbformat');

    for (const [content, code] of [
      ['not json', 'bad_notebook'],
      ['{"cells":1,"nbformat":4}', 'bad_notebook'],
      ['{"cells":[]}', 'bad_notebook'],
      [42, 'bad_notebook'],
      ['x'.repeat(1001), 'too_large'],
    ] as const) {
      const p = t.client.exportNotebook('a.ipynb');
      t.deliver(t.result({ id: t.lastId(), ok: true, content }));
      await expect(p).rejects.toMatchObject({ code });
    }
  });

  it('counts the size in UTF-8 bytes, not UTF-16 units', async () => {
    const t = setup();
    // 600 characters, 1200 bytes: under the 1000 limit by .length, over it by bytes.
    const p = t.client.exportNotebook('a.ipynb');
    t.deliver(t.result({ id: t.lastId(), ok: true, content: 'é'.repeat(600) }));
    await expect(p).rejects.toMatchObject({ code: 'too_large', sizeBytes: 1200 });
  });

  it('reports ready from the page, and only from the right sender', () => {
    const t = setup();
    const ready = { ns: NS, v: VERSION, type: 'ready' };
    t.deliver(ready, t.frame, 'https://evil.test');
    expect(t.onReady).not.toHaveBeenCalled();
    t.deliver(ready);
    expect(t.onReady).toHaveBeenCalledTimes(1);
  });

  it('dispose rejects what is pending and stops listening', async () => {
    const t = setup();
    const p = t.client.hello();
    t.client.dispose();
    await expect(p).rejects.toMatchObject({ code: 'disposed' });
    expect(t.getHandler()).toBeNull();
    await expect(t.client.hello()).rejects.toMatchObject({ code: 'disposed' });
  });
});
