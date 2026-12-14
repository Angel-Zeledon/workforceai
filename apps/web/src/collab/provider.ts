/**
 * Browser side of the co-editing socket: keeps one Yjs document in step with the server's room.
 *
 * - Everything the server sends is applied with origin `remote`; every other local change goes out
 *   as an `update` frame, or is remembered (`dirty`) while offline and sent whole after reconnecting
 *   (Yjs ignores what the server already has, so this is safe to repeat).
 * - `lastSeq` is the last server sequence number seen. Frames arrive in order, so it also means
 *   "everything up to here is applied"; that is what makes client-driven compaction safe.
 * - After a reset (a version was restored) the document is replaced and `onDoc` fires.
 */
import * as Y from 'yjs';
import { base64Of, bytesOf, isSeeded, ORIGIN, seedDoc } from './model';

export type CollabStatus = 'connecting' | 'live' | 'offline' | 'denied' | 'disabled' | 'full';
export type CollabRole = 'editor' | 'viewer';

export interface Presence {
  cell?: string;
  anchor?: number;
  head?: number;
  typing?: boolean;
  kind?: string;
}

export interface CollabPeer {
  conn: string;
  user: { id: string; name: string };
  color: string;
  role: CollabRole;
  p: Presence | null;
}

export interface SocketLike {
  readyState: number;
  send(data: string): void;
  close(code?: number): void;
  onopen: ((ev?: unknown) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onclose: ((ev: { code: number }) => void) | null;
  onerror: ((ev?: unknown) => void) | null;
}

export interface Ticket {
  ticket: string;
  ws_path: string;
  role: CollabRole;
}

export interface ProviderOptions {
  fetchTicket: () => Promise<Ticket>;
  wsUrl: (path: string) => string;
  createSocket?: (url: string) => SocketLike;
  /** Content for a brand-new live document; called when the server says this client seeds it. */
  seed?: () => Record<string, unknown> | Promise<Record<string, unknown>>;
  onStatus?: (s: CollabStatus) => void;
  onPeers?: (peers: CollabPeer[], me: CollabPeer | null, leader: string | null) => void;
  onRole?: (r: CollabRole, capped: boolean) => void;
  onDoc?: (doc: Y.Doc) => void;
  onSaved?: (version: number | null) => void;
  onComments?: (cell: string | null) => void;
  onError?: (code: string, message: string) => void;
  pingMs?: number;
  presenceMs?: number;
  backoffMinMs?: number;
  backoffMaxMs?: number;
}

const OPEN = 1;
/** Codes the server closes with. */
const CLOSE = { reset: 4205, unauthorised: 4401, forbidden: 4403, disabled: 4404, full: 4429 } as const;

export class CollabProvider {
  doc: Y.Doc;
  status: CollabStatus = 'connecting';
  role: CollabRole = 'viewer';
  capped = false;
  me: CollabPeer | null = null;
  leader: string | null = null;
  epoch: number | null = null;
  lastSeq = 0;
  dirty = false;
  readonly peers = new Map<string, CollabPeer>();

  private sock: SocketLike | null = null;
  private destroyed = false;
  private attempt = 0;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private presenceTimer: ReturnType<typeof setTimeout> | null = null;
  private pendingPresence: Presence | null | undefined;
  private compactAfter = 200;
  private readonly onUpdate = (update: Uint8Array, origin: unknown) => {
    if (origin === ORIGIN.remote) return;
    if (this.role !== 'editor') return;
    if (this.sock && this.sock.readyState === OPEN && this.status === 'live') {
      this.sock.send(JSON.stringify({ t: 'update', u: base64Of(update) }));
    } else {
      this.dirty = true;
    }
  };

  constructor(
    private readonly opts: ProviderOptions,
    doc?: Y.Doc,
  ) {
    this.doc = doc ?? new Y.Doc();
    this.doc.on('update', this.onUpdate);
  }

  connect(): void {
    if (this.destroyed) return;
    this.setStatus(this.attempt === 0 ? 'connecting' : 'offline');
    void this.open();
  }

  destroy(): void {
    this.destroyed = true;
    this.clearTimers();
    this.doc.off('update', this.onUpdate);
    const s = this.sock;
    this.sock = null;
    if (s) {
      s.onclose = s.onmessage = s.onerror = s.onopen = null;
      try {
        s.close(1000);
      } catch {
        /* already closed */
      }
    }
  }

  /** Where my cursor is. Sent at most every `presenceMs`; `null` clears it. */
  setPresence(p: Presence | null): void {
    this.pendingPresence = p;
    if (this.presenceTimer) return;
    this.presenceTimer = setTimeout(() => {
      this.presenceTimer = null;
      const next = this.pendingPresence;
      this.pendingPresence = undefined;
      if (next !== undefined) this.sendFrame({ t: 'presence', p: next });
    }, this.opts.presenceMs ?? 100);
  }

  sendFrame(frame: Record<string, unknown>): void {
    if (this.sock && this.sock.readyState === OPEN) this.sock.send(JSON.stringify(frame));
  }

  /** Everything this client holds, as one update (what a compaction stores). */
  state(): Uint8Array {
    return Y.encodeStateAsUpdate(this.doc);
  }

  private setStatus(s: CollabStatus): void {
    if (this.status === s) return;
    this.status = s;
    this.opts.onStatus?.(s);
  }

  private clearTimers(): void {
    if (this.retryTimer) clearTimeout(this.retryTimer);
    if (this.pingTimer) clearInterval(this.pingTimer);
    if (this.presenceTimer) clearTimeout(this.presenceTimer);
    this.retryTimer = this.pingTimer = this.presenceTimer = null;
  }

  private schedule(delay?: number): void {
    if (this.destroyed || this.retryTimer) return;
    const min = this.opts.backoffMinMs ?? 800;
    const max = this.opts.backoffMaxMs ?? 15_000;
    const wait = delay ?? Math.min(max, min * 2 ** Math.min(this.attempt, 6)) * (0.75 + Math.random() * 0.5);
    this.attempt++;
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      void this.open();
    }, wait);
  }

  private async open(): Promise<void> {
    if (this.destroyed) return;
    let ticket: Ticket;
    try {
      ticket = await this.opts.fetchTicket();
    } catch (e) {
      if (this.destroyed) return;
      const code = (e as { code?: string }).code;
      const status = (e as { status?: number }).status;
      if (code === 'collab_disabled') this.setStatus('disabled');
      else if (status === 402 || status === 403 || status === 404) {
        this.setStatus('denied');
        this.opts.onError?.(code ?? 'forbidden', String((e as Error).message ?? ''));
      } else {
        this.setStatus('offline');
        this.schedule();
      }
      return;
    }
    if (this.destroyed) return;
    const url = this.opts.wsUrl(ticket.ws_path);
    const sock = this.opts.createSocket ? this.opts.createSocket(url) : (new WebSocket(url) as unknown as SocketLike);
    this.sock = sock;
    sock.onopen = () => {
      sock.send(JSON.stringify({ t: 'hello', ticket: ticket.ticket, since: this.lastSeq, epoch: this.epoch }));
    };
    sock.onmessage = (ev) => {
      if (typeof ev.data === 'string') this.handle(ev.data);
    };
    sock.onerror = () => undefined;
    sock.onclose = (ev) => this.closed(sock, ev.code);
  }

  private closed(sock: SocketLike, code: number): void {
    if (this.sock !== sock) return;
    this.sock = null;
    if (this.pingTimer) clearInterval(this.pingTimer);
    this.pingTimer = null;
    this.peers.clear();
    this.emitPeers();
    if (this.destroyed) return;
    if (code === CLOSE.disabled) return this.setStatus('disabled');
    if (code === CLOSE.forbidden) return this.setStatus('denied');
    if (code === CLOSE.full) {
      this.setStatus('full');
      return this.schedule(15_000);
    }
    if (code === CLOSE.reset) {
      this.attempt = 0;
      this.setStatus('connecting');
      return this.schedule(50);
    }
    this.setStatus('offline');
    this.schedule();
  }

  private emitPeers(): void {
    this.opts.onPeers?.([...this.peers.values()], this.me, this.leader);
  }

  private replaceDoc(): void {
    this.doc.off('update', this.onUpdate);
    this.doc = new Y.Doc();
    this.doc.on('update', this.onUpdate);
    this.lastSeq = 0;
    this.dirty = false;
    this.opts.onDoc?.(this.doc);
  }

  private handle(text: string): void {
    let f: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
    try {
      f = JSON.parse(text);
    } catch {
      return;
    }
    switch (f.t) {
      case 'ready':
        return void this.onReady(f);
      case 'update':
        Y.applyUpdate(this.doc, bytesOf(f.u), ORIGIN.remote);
        this.lastSeq = Math.max(this.lastSeq, f.seq);
        return;
      case 'ack':
        this.lastSeq = Math.max(this.lastSeq, f.seq);
        if (f.compact) this.sendFrame({ t: 'compact', upto: this.lastSeq, u: base64Of(this.state()) });
        return;
      case 'presence': {
        const p = this.peers.get(f.conn);
        if (p) {
          p.p = f.p ?? null;
          this.emitPeers();
        }
        return;
      }
      case 'join':
        this.peers.set(f.peer.conn, f.peer);
        this.leader = f.leader ?? null;
        return this.emitPeers();
      case 'leave':
        this.peers.delete(f.peer);
        this.leader = f.leader ?? null;
        return this.emitPeers();
      case 'role':
        this.role = f.role;
        if (this.me) this.me.role = f.role;
        this.opts.onRole?.(this.role, this.capped);
        return this.emitPeers();
      case 'comments':
        return this.opts.onComments?.(f.cell ?? null);
      case 'saved':
        return this.opts.onSaved?.(f.version ?? null);
      case 'error':
        this.opts.onError?.(f.code, f.message);
        if (f.fatal) {
          if (f.code === 'collab_disabled') this.setStatus('disabled');
          else if (f.code === 'collab_room_full' || f.code === 'collab_rooms_full') this.setStatus('full');
          else if (f.code !== 'collab_ticket_invalid') this.setStatus('denied');
        }
        return;
      default:
    }
  }

  private async onReady(f: Record<string, any>): Promise<void> { // eslint-disable-line @typescript-eslint/no-explicit-any
    if (f.reset || (this.epoch !== null && f.epoch !== this.epoch)) this.replaceDoc();
    this.epoch = f.epoch;
    this.attempt = 0;
    this.role = f.you.role;
    this.capped = !!f.you.capped;
    this.me = f.you;
    this.leader = f.leader ?? null;
    this.compactAfter = f.limits?.compact_after ?? 200;
    this.peers.clear();
    for (const p of f.peers as CollabPeer[]) this.peers.set(p.conn, p);
    Y.transact(
      this.doc,
      () => {
        if (f.snapshot) {
          Y.applyUpdate(this.doc, bytesOf(f.snapshot.u), ORIGIN.remote);
          this.lastSeq = Math.max(this.lastSeq, f.snapshot.seq);
        }
        for (const u of f.updates as { seq: number; u: string }[]) {
          Y.applyUpdate(this.doc, bytesOf(u.u), ORIGIN.remote);
          this.lastSeq = Math.max(this.lastSeq, u.seq);
        }
      },
      ORIGIN.remote,
    );
    this.lastSeq = Math.max(this.lastSeq, f.seq ?? 0);
    this.setStatus('live');
    this.opts.onRole?.(this.role, this.capped);
    this.emitPeers();
    if (this.pingTimer) clearInterval(this.pingTimer);
    this.pingTimer = setInterval(() => this.sendFrame({ t: 'ping' }), this.opts.pingMs ?? 25_000);
    if (this.role === 'editor') {
      if (f.seed && !isSeeded(this.doc) && this.opts.seed) {
        const content = await this.opts.seed();
        if (!this.destroyed && !isSeeded(this.doc)) seedDoc(this.doc, content);
      } else if (this.dirty) {
        // Edits made while offline: send everything; what the server has already is ignored.
        this.sendFrame({ t: 'update', u: base64Of(this.state()) });
      }
      this.dirty = false;
    }
    void this.compactAfter;
  }
}
