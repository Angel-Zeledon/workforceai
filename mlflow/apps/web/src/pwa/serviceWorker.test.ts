// @vitest-environment node
/**
 * The service worker is plain JS in /public. Load it in a sandbox with a fake
 * worker scope and check the one thing that matters most: it must never touch
 * API / user-data requests, and it must serve the offline page for navigations.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import vm from 'node:vm';
import { describe, expect, it, vi } from 'vitest';

const SRC = readFileSync(resolve(__dirname, '../../public/sw.js'), 'utf8');

type Handler = (e: unknown) => void;

function load() {
  const handlers: Record<string, Handler> = {};
  const store = new Map<string, Map<string, unknown>>();
  const caches = {
    open: async (name: string) => {
      if (!store.has(name)) store.set(name, new Map());
      const m = store.get(name)!;
      return {
        add: async (r: { url?: string } | string) => void m.set(typeof r === 'string' ? r : (r.url ?? ''), 'cached'),
        put: async (r: { url: string }, v: unknown) => void m.set(r.url, v),
        match: async (r: { url?: string } | string) => m.get(typeof r === 'string' ? r : (r.url ?? '')),
        keys: async () => [...m.keys()],
        delete: async (k: string) => m.delete(k),
      };
    },
    keys: async () => [...store.keys()],
    delete: async (k: string) => store.delete(k),
  };
  const self = {
    location: { origin: 'https://app.test' },
    addEventListener: (type: string, fn: Handler) => (handlers[type] = fn),
    skipWaiting: vi.fn(),
    clients: { claim: vi.fn() },
  };
  vm.runInNewContext(SRC, {
    self,
    caches,
    URL,
    Request: class {
      url: string;
      constructor(u: string) {
        this.url = u;
      }
    },
    Response: { error: () => 'ERR' },
    fetch: () => Promise.reject(new Error('offline')),
  });
  return { handlers, self, store };
}

function fetchEvent(path: string, init: { method?: string; mode?: string; headers?: Record<string, string> } = {}) {
  const headers = new Map(Object.entries(init.headers ?? {}));
  const respondWith = vi.fn();
  const event = {
    request: {
      url: `https://app.test${path}`,
      method: init.method ?? 'GET',
      mode: init.mode ?? 'cors',
      headers: { has: (k: string) => headers.has(k) },
    },
    respondWith,
  };
  return { event, respondWith };
}

describe('sw.js', () => {
  it('is stamped with a version placeholder the build replaces', () => {
    expect(SRC).toContain("'__SW_VERSION__'");
  });

  it.each(['/api/v1/me', '/api/v1/runs/1/events/ws', '/ws/x', '/llm/v1/chat', '/mcp', '/s/tok', '/f/tok', '/c/tok', '/embed/d/tok', '/p/x.csv', '/a/tok', '/healthz', '/.well-known/x'])(
    'never intercepts %s',
    (path) => {
      const { handlers } = load();
      const { event, respondWith } = fetchEvent(path, { mode: 'navigate' });
      handlers.fetch!(event);
      expect(respondWith).not.toHaveBeenCalled();
    },
  );

  it('never intercepts non-GET, Range or Authorization requests', () => {
    const { handlers } = load();
    const inits: { method?: string; headers?: Record<string, string> }[] = [{ method: 'POST' }, { headers: { range: 'bytes=0-1' } }, { headers: { authorization: 'Bearer x' } }];
    for (const init of inits) {
      const { event, respondWith } = fetchEvent('/assets/app.js', init);
      handlers.fetch!(event);
      expect(respondWith).not.toHaveBeenCalled();
    }
  });

  it('handles hashed assets and falls back to the offline page for navigations', async () => {
    const { handlers } = load();
    const asset = fetchEvent('/assets/app-123.js');
    handlers.fetch!(asset.event);
    expect(asset.respondWith).toHaveBeenCalled();
    // Offline and nothing cached: the fetch rejects; that must not leak as an unhandled rejection here.
    await (asset.respondWith.mock.calls[0]![0] as Promise<unknown>).catch(() => undefined);

    const install = { waitUntil: vi.fn() };
    handlers.install!(install);
    await install.waitUntil.mock.calls[0]![0];

    const nav = fetchEvent('/workspaces/w1', { mode: 'navigate' });
    handlers.fetch!(nav.event);
    expect(nav.respondWith).toHaveBeenCalled();
    await expect(nav.respondWith.mock.calls[0]![0]).resolves.toBe('cached');
  });

  it('deletes caches of older versions on activate', async () => {
    const { handlers, store } = load();
    store.set('mymlflow-shell-old', new Map());
    store.set('other-app-cache', new Map());
    const install = { waitUntil: vi.fn() };
    handlers.install!(install);
    await install.waitUntil.mock.calls[0]![0];
    const activate = { waitUntil: vi.fn() };
    handlers.activate!(activate);
    await activate.waitUntil.mock.calls[0]![0];
    expect(store.has('mymlflow-shell-old')).toBe(false);
    expect(store.has('other-app-cache')).toBe(true);
    expect([...store.keys()].some((k) => k.startsWith('mymlflow-shell-__SW_VERSION__'))).toBe(true);
  });

  it('only takes over when the page asks', () => {
    const { handlers, self } = load();
    handlers.message!({ data: { type: 'noise' } });
    expect(self.skipWaiting).not.toHaveBeenCalled();
    handlers.message!({ data: { type: 'SKIP_WAITING' } });
    expect(self.skipWaiting).toHaveBeenCalled();
  });
});
