/** Offline outbox of DRAFTS for the frontline view (`/campo`). A person without signal keeps working: what they write
 *  waits here and goes out when the phone is back online.
 *
 *  Rules (tests: outbox.test.mjs):
 *   - only drafts: a ticket, a maintenance notice, a photo waiting to be read. Nothing the server answered (counts,
 *     tickets of others, files, tables) is ever stored here;
 *   - encrypted at rest with AES-GCM; the key is non-extractable and lives next to the drafts, so a copy of the browser's
 *     storage without the browser profile is unreadable;
 *   - bound to one person: another person signing in on the same phone finds it empty (and it is wiped);
 *   - cleared on logout;
 *   - small: 20 drafts, 6 MB each; an old draft (14 days) is dropped instead of being sent as if it were new.
 *  The storage is an adapter: IndexedDB in the browser, a Map in the tests. */

export type DraftKind = "ticket" | "notice" | "photo";
export const DRAFT_KINDS: DraftKind[] = ["ticket", "notice", "photo"];
export const MAX_DRAFTS = 20;
export const MAX_DRAFT_BYTES = 6 * 1024 * 1024;
export const MAX_AGE_MS = 14 * 24 * 3600 * 1000;

/** What a draft carries. Text fields are typed by the person; a photo is the bytes the camera gave (base64). */
export interface DraftPayload {
  dept?: string; title?: string; text?: string; kind?: string; shift?: string; name?: string; mime?: string; image_b64?: string;
}
export interface Draft { id: string; kind: DraftKind; at: number; payload: DraftPayload }
export interface Slot { id: string; at: number; iv: Uint8Array; data: Uint8Array }

export interface OutboxStore {
  get(key: string): Promise<unknown>;
  put(key: string, value: unknown): Promise<void>;
  del(key: string): Promise<void>;
  keys(): Promise<string[]>;
  clear(): Promise<void>;
}

const OWNER = "meta:owner";
const KEY = "meta:key";
const slotKey = (id: string) => `slot:${id}`;

const enc = new TextEncoder();
const dec = new TextDecoder();
const subtle = (): SubtleCrypto => globalThis.crypto.subtle;

/** The in-memory store (tests, and a browser without IndexedDB: nothing survives a reload, which is safe). */
export function memoryStore(): OutboxStore & { raw: Map<string, unknown> } {
  const raw = new Map<string, unknown>();
  return {
    raw,
    get: async (k) => raw.get(k),
    put: async (k, v) => { raw.set(k, v); },
    del: async (k) => { raw.delete(k); },
    keys: async () => [...raw.keys()],
    clear: async () => { raw.clear(); },
  };
}

/** IndexedDB, with the CryptoKey stored as a non-extractable object. Null where the browser has none. */
export function idbStore(name = "aiw-outbox"): OutboxStore | null {
  if (typeof indexedDB === "undefined") return null;
  const open = (): Promise<IDBDatabase> => new Promise((res, rej) => {
    const r = indexedDB.open(name, 1);
    r.onupgradeneeded = () => r.result.createObjectStore("kv");
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  const run = async <T,>(mode: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> => {
    const db = await open();
    return new Promise<T>((res, rej) => {
      const tx = db.transaction("kv", mode);
      const rq = f(tx.objectStore("kv"));
      tx.oncomplete = () => { db.close(); res(rq.result); };
      tx.onerror = () => { db.close(); rej(tx.error); };
    });
  };
  return {
    get: (k) => run("readonly", (s) => s.get(k)),
    put: async (k, v) => { await run("readwrite", (s) => s.put(v, k)); },
    del: async (k) => { await run("readwrite", (s) => s.delete(k)); },
    keys: async () => (await run("readonly", (s) => s.getAllKeys())).map(String),
    clear: async () => { await run("readwrite", (s) => s.clear()); },
  };
}

async function keyFor(store: OutboxStore): Promise<CryptoKey> {
  const have = (await store.get(KEY)) as CryptoKey | undefined;
  if (have) return have;
  const k = await subtle().generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  await store.put(KEY, k);
  return k;
}

const toBytes = (v: unknown): Uint8Array => (v instanceof Uint8Array ? v : new Uint8Array(v as ArrayBuffer));

export class Outbox {
  private store: OutboxStore;
  private owner: string;
  private now: () => number;
  constructor(store: OutboxStore, owner: string, now: () => number = Date.now) { this.store = store; this.owner = owner; this.now = now; }

  /** Binds the outbox to the person. Another person's drafts are wiped, never read. */
  async open(): Promise<void> {
    if (!this.owner) throw new Error("no_owner");
    const cur = await this.store.get(OWNER);
    if (cur !== undefined && cur !== this.owner) await this.store.clear();
    await this.store.put(OWNER, this.owner);
  }

  /** Why a draft is refused (null = fine): the kind is not a draft kind, or it is too big. */
  static problem(kind: string, payload: DraftPayload): "kind" | "size" | null {
    if (!(DRAFT_KINDS as string[]).includes(kind)) return "kind";
    return JSON.stringify(payload).length > MAX_DRAFT_BYTES * 1.4 ? "size" : null;
  }

  async add(kind: DraftKind, payload: DraftPayload): Promise<Draft> {
    const bad = Outbox.problem(kind, payload);
    if (bad) throw new Error(bad);
    await this.open();
    await this.prune();
    if ((await this.slots()).length >= MAX_DRAFTS) throw new Error("full");
    const id = `${this.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
    const key = await keyFor(this.store);
    const iv = globalThis.crypto.getRandomValues(new Uint8Array(12));
    const body = enc.encode(JSON.stringify({ kind, payload }));
    const data = new Uint8Array(await subtle().encrypt({ name: "AES-GCM", iv }, key, body));
    const at = this.now();
    await this.store.put(slotKey(id), { id, at, iv, data } satisfies Slot);
    return { id, kind, at, payload };
  }

  private async slots(): Promise<Slot[]> {
    const out: Slot[] = [];
    for (const k of await this.store.keys()) if (k.startsWith("slot:")) { const s = (await this.store.get(k)) as Slot | undefined; if (s) out.push(s); }
    return out.sort((a, b) => a.at - b.at);
  }

  private async prune() {
    for (const s of await this.slots()) if (this.now() - s.at > MAX_AGE_MS) await this.store.del(slotKey(s.id));
  }

  /** The drafts, oldest first. A slot that cannot be read (another key, tampering) is deleted. */
  async list(): Promise<Draft[]> {
    const cur = await this.store.get(OWNER);
    if (cur !== this.owner) { await this.store.clear(); return []; }
    await this.prune();
    const key = await keyFor(this.store);
    const out: Draft[] = [];
    for (const s of await this.slots()) {
      try {
        const plain = await subtle().decrypt({ name: "AES-GCM", iv: toBytes(s.iv) as BufferSource }, key, toBytes(s.data) as BufferSource);
        const j = JSON.parse(dec.decode(plain)) as { kind: DraftKind; payload: DraftPayload };
        if (!(DRAFT_KINDS as string[]).includes(j.kind)) throw new Error("kind");
        out.push({ id: s.id, kind: j.kind, at: s.at, payload: j.payload });
      } catch { await this.store.del(slotKey(s.id)); }
    }
    return out;
  }

  async remove(id: string): Promise<void> { await this.store.del(slotKey(id)); }

  async count(): Promise<number> { return (await this.list()).length; }

  /** Sends what waits, one by one, oldest first. `send` resolves when the server took it. A network failure stops the run
   *  (the rest waits); a refusal of the server (a 4xx: the draft cannot be accepted as it is) is reported and the draft
   *  stays so the person can fix or discard it. Returns what went out and what is stuck. */
  async flush(send: (d: Draft) => Promise<void>, isNetworkError: (e: unknown) => boolean): Promise<{ sent: number; stuck: { id: string; error: unknown }[]; offline: boolean }> {
    let sent = 0; const stuck: { id: string; error: unknown }[] = [];
    for (const d of await this.list()) {
      try { await send(d); await this.remove(d.id); sent++; }
      catch (e) { if (isNetworkError(e)) return { sent, stuck, offline: true }; stuck.push({ id: d.id, error: e }); }
    }
    return { sent, stuck, offline: false };
  }

  /** Logout: everything goes, the key included. */
  async wipe(): Promise<void> { await this.store.clear(); }
}

/** Is the error «no connection» (so the draft waits) and not a refusal of the server? */
export const isNetworkError = (e: unknown): boolean => {
  if (e && typeof e === "object" && "status" in e && typeof (e as { status: unknown }).status === "number") return false;
  return true;
};

/** Wipes the outbox of this browser, whoever it belonged to. Called on logout. Never throws. */
export async function clearOutbox(store: OutboxStore | null = idbStore()): Promise<void> {
  try { await store?.clear(); } catch { /* nothing to clear */ }
}

/** base64 of bytes without going through a giant string spread. */
export function b64(bytes: Uint8Array): string {
  let s = ""; for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
export function fromB64(s: string): Uint8Array { const bin = atob(s); const out = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i); return out; }
