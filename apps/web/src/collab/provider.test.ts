import { afterEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { base64Of, bytesOf, cellsOf, isSeeded, setCellSource } from './model';
import { CollabProvider, type CollabRole, type ProviderOptions, type SocketLike } from './provider';

const NB = { nbformat: 4, nbformat_minor: 5, metadata: {}, cells: [{ id: 'c1', cell_type: 'code', source: 'one' }] };

/** A tiny in-memory stand-in for the server's room: orders updates, stores them, forwards them. */
class FakeServer {
  log: { seq: number; u: string }[] = [];
  epoch = 1;
  seeder: FakeSocket | null = null;
  socks: FakeSocket[] = [];
  roles: CollabRole[] = [];
  compactHint = false;
  received: Record<string, any>[] = []; // eslint-disable-line @typescript-eslint/no-explicit-any
  n = 0;

  create(): FakeSocket {
    const s = new FakeSocket(this, `c${++this.n}`, this.roles.shift() ?? 'editor');
    this.socks.push(s);
    return s;
  }

  handle(s: FakeSocket, text: string) {
    const f = JSON.parse(text);
    this.received.push({ ...f, _conn: s.conn });
    if (f.t === 'hello') {
      const reset = f.epoch !== null && f.epoch !== this.epoch;
      const since = reset ? 0 : f.since;
      const seed = this.log.length === 0 && s.role === 'editor' && !this.seeder;
      if (seed) this.seeder = s;
      s.push({
        t: 'ready',
        you: { conn: s.conn, user: { id: s.conn, name: s.conn }, color: '#123456', role: s.role, p: null, capped: false },
        epoch: this.epoch,
        reset,
        seq: this.log.length,
        snapshot: null,
        updates: this.log.filter((u) => u.seq > since),
        peers: this.socks.filter((o) => o !== s && o.open).map((o) => o.peer()),
        seed,
        leader: s.conn,
        limits: { compact_after: 3 },
      });
      for (const o of this.socks) if (o !== s && o.open) o.push({ t: 'join', peer: s.peer(), leader: s.conn });
    } else if (f.t === 'update' && s.role === 'editor') {
      const seq = this.log.length + 1;
      this.log.push({ seq, u: f.u });
      if (this.seeder === s) this.seeder = null;
      for (const o of this.socks) if (o !== s && o.open) o.push({ t: 'update', seq, u: f.u, by: s.conn });
      s.push({ t: 'ack', seq, ...(this.compactHint ? { compact: true } : {}) });
    } else if (f.t === 'presence') {
      for (const o of this.socks) if (o !== s && o.open) o.push({ t: 'presence', conn: s.conn, p: f.p });
    }
  }

  reset() {
    this.log = [];
    this.epoch++;
    this.seeder = null;
    for (const s of [...this.socks]) s.drop(4205);
  }
}

class FakeSocket implements SocketLike {
  readyState = 0;
  onopen: SocketLike['onopen'] = null;
  onmessage: SocketLike['onmessage'] = null;
  onclose: SocketLike['onclose'] = null;
  onerror: SocketLike['onerror'] = null;
  open = false;
  constructor(
    private server: FakeServer,
    readonly conn: string,
    readonly role: CollabRole,
  ) {
    queueMicrotask(() => {
      this.readyState = 1;
      this.open = true;
      this.onopen?.();
    });
  }
  peer() {
    return { conn: this.conn, user: { id: this.conn, name: this.conn }, color: '#123456', role: this.role, p: null };
  }
  send(data: string) {
    if (this.open) queueMicrotask(() => this.open && this.server.handle(this, data));
  }
  push(frame: object) {
    queueMicrotask(() => this.open && this.onmessage?.({ data: JSON.stringify(frame) }));
  }
  drop(code = 1006) {
    if (!this.open) return;
    this.open = false;
    this.readyState = 3;
    this.onclose?.({ code });
  }
  close() {
    this.drop(1000);
  }
}

const providers: CollabProvider[] = [];
function make(server: FakeServer, extra: Partial<ProviderOptions> = {}) {
  const p = new CollabProvider({
    fetchTicket: async () => ({ ticket: 't', ws_path: '/ws', role: 'editor' }),
    wsUrl: (path) => path,
    createSocket: () => server.create(),
    seed: () => NB,
    backoffMinMs: 5,
    backoffMaxMs: 20,
    presenceMs: 5,
    ...extra,
  });
  providers.push(p);
  p.connect();
  return p;
}
const live = (p: CollabProvider) => vi.waitFor(() => expect(p.status).toBe('live'));
const text = (p: CollabProvider) => cellsOf(p.doc)[0]?.source;

afterEach(() => {
  for (const p of providers.splice(0)) p.destroy();
});

describe('CollabProvider', () => {
  it('seeds a new document from the first editor and gives it to the next one', async () => {
    const server = new FakeServer();
    const a = make(server);
    await live(a);
    await vi.waitFor(() => expect(server.log.length).toBe(1));
    expect(isSeeded(a.doc)).toBe(true);
    const b = make(server);
    await live(b);
    await vi.waitFor(() => expect(text(b)).toBe('one'));
    expect(server.received.filter((f) => f.t === 'update').length).toBe(1); // b did not seed again
  });

  it('sends edits to the others and converges on concurrent edits', async () => {
    const server = new FakeServer();
    const a = make(server);
    await live(a);
    await vi.waitFor(() => expect(server.log.length).toBe(1));
    const b = make(server);
    await live(b);
    await vi.waitFor(() => expect(text(b)).toBe('one'));
    setCellSource(a.doc, 'c1', 'ONE');
    setCellSource(b.doc, 'c1', 'one!!');
    await vi.waitFor(() => {
      expect(text(a)).toBe('ONE!!');
      expect(text(b)).toBe('ONE!!');
    });
    expect(a.lastSeq).toBe(b.lastSeq);
  });

  it('keeps offline edits and sends them after reconnecting', async () => {
    const server = new FakeServer();
    const a = make(server);
    await live(a);
    await vi.waitFor(() => expect(server.log.length).toBe(1));
    const b = make(server);
    await live(b);
    await vi.waitFor(() => expect(text(b)).toBe('one'));
    server.socks.find((s) => s.conn === 'c1')!.drop(1006);
    await vi.waitFor(() => expect(a.status).toBe('offline'));
    setCellSource(a.doc, 'c1', 'one (offline)');
    expect(a.dirty).toBe(true);
    await live(a);
    await vi.waitFor(() => expect(text(b)).toBe('one (offline)'));
    expect(a.dirty).toBe(false);
  });

  it('a viewer follows along and never sends an update', async () => {
    const server = new FakeServer();
    const a = make(server);
    await live(a);
    await vi.waitFor(() => expect(server.log.length).toBe(1));
    server.roles.push('viewer');
    const v = make(server);
    await live(v);
    expect(v.role).toBe('viewer');
    setCellSource(a.doc, 'c1', 'edited');
    await vi.waitFor(() => expect(text(v)).toBe('edited'));
    setCellSource(v.doc, 'c1', 'local only');
    await new Promise((r) => setTimeout(r, 30));
    expect(server.received.filter((f) => f.t === 'update' && f._conn === 'c2')).toEqual([]);
  });

  it('starts over with a new document when the server resets it', async () => {
    const server = new FakeServer();
    const docs: Y.Doc[] = [];
    const a = make(server, { onDoc: (d) => docs.push(d) });
    await live(a);
    await vi.waitFor(() => expect(server.log.length).toBe(1));
    const before = a.doc;
    server.reset();
    await vi.waitFor(() => expect(docs.length).toBe(1));
    expect(a.doc).not.toBe(before);
    await vi.waitFor(() => expect(server.log.length).toBe(1)); // re-seeded from the (restored) notebook
    expect(a.epoch).toBe(2);
  });

  it('compacts when the server asks, reporting how far it has applied', async () => {
    const server = new FakeServer();
    const a = make(server);
    await live(a);
    await vi.waitFor(() => expect(server.log.length).toBe(1));
    server.compactHint = true;
    setCellSource(a.doc, 'c1', 'two');
    await vi.waitFor(() => expect(server.received.some((f) => f.t === 'compact')).toBe(true));
    const c = server.received.find((f) => f.t === 'compact')!;
    expect(c.upto).toBe(2);
    const probe = new Y.Doc();
    Y.applyUpdate(probe, bytesOf(c.u));
    expect(cellsOf(probe)[0].source).toBe('two');
    expect(base64Of(bytesOf(c.u))).toBe(c.u);
  });

  it('reports the ticket failures as a status, not a retry loop', async () => {
    const server = new FakeServer();
    const off = make(server, {
      fetchTicket: async () => {
        throw Object.assign(new Error('off'), { code: 'collab_disabled', status: 409 });
      },
    });
    await vi.waitFor(() => expect(off.status).toBe('disabled'));
    const errors: string[] = [];
    const denied = make(server, {
      fetchTicket: async () => {
        throw Object.assign(new Error('no'), { status: 404 });
      },
      onError: (c) => errors.push(c),
    });
    await vi.waitFor(() => expect(denied.status).toBe('denied'));
    expect(server.n).toBe(0);
  });

  it('retries after a network failure to get a ticket', async () => {
    const server = new FakeServer();
    let tries = 0;
    const p = make(server, {
      fetchTicket: async () => {
        if (++tries < 3) throw new Error('network');
        return { ticket: 't', ws_path: '/ws', role: 'editor' as const };
      },
    });
    await live(p);
    expect(tries).toBe(3);
  });

  it('sends only the latest cursor when it moves fast', async () => {
    const server = new FakeServer();
    const a = make(server);
    await live(a);
    a.setPresence({ cell: 'c1', anchor: 1, head: 1 });
    a.setPresence({ cell: 'c1', anchor: 2, head: 2 });
    a.setPresence({ cell: 'c1', anchor: 3, head: 3 });
    await vi.waitFor(() => expect(server.received.some((f) => f.t === 'presence')).toBe(true));
    await new Promise((r) => setTimeout(r, 20));
    const sent = server.received.filter((f) => f.t === 'presence');
    expect(sent.length).toBe(1);
    expect(sent[0].p.anchor).toBe(3);
  });

  it('tracks the people in the room', async () => {
    const server = new FakeServer();
    const seen: number[] = [];
    const a = make(server, { onPeers: (list) => seen.push(list.length) });
    await live(a);
    const b = make(server);
    await live(b);
    await vi.waitFor(() => expect(a.peers.size).toBe(1));
    b.destroy();
    expect(seen).toContain(1);
  });
});
