// Unit tests of the offline outbox of drafts (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { Outbox, memoryStore, clearOutbox, isNetworkError, MAX_DRAFTS, MAX_AGE_MS, b64, fromB64 } from "./outbox.ts";

const note = { text: "La bomba 3 vibra", dept: "ops" };

test("a draft is encrypted at rest: the plain text is nowhere in the storage", async () => {
  const st = memoryStore();
  const ob = new Outbox(st, "ana");
  await ob.add("notice", { text: "secreto-del-almacen-77", dept: "ops" });
  const dump = JSON.stringify([...st.raw.entries()].map(([k, v]) => [k, v instanceof Object && "data" in v ? Array.from(v.data) : String(v)]));
  assert.ok(!dump.includes("secreto-del-almacen-77"));
  const [d] = await ob.list();
  assert.equal(d.payload.text, "secreto-del-almacen-77");
});

test("only drafts are accepted: nothing else can be put in the outbox", async () => {
  const ob = new Outbox(memoryStore(), "ana");
  await assert.rejects(() => ob.add("inventory", { text: "x" }), /kind/);
  await assert.rejects(() => ob.add("table", { text: "x" }), /kind/);
  assert.equal(Outbox.problem("ticket", { text: "x".repeat(9 * 1024 * 1024) }), "size");
});

test("it is cleared on logout, the key included, and a draft does not survive it", async () => {
  const st = memoryStore();
  const ob = new Outbox(st, "ana");
  await ob.add("ticket", { title: "VPN" });
  await clearOutbox(st);
  assert.equal(st.raw.size, 0);
  assert.deepEqual(await new Outbox(st, "ana").list(), []);
});

test("another person on the same phone never reads the drafts of the first", async () => {
  const st = memoryStore();
  await new Outbox(st, "ana").add("notice", note);
  const bob = new Outbox(st, "bob");
  assert.deepEqual(await bob.list(), []);
  assert.equal(st.raw.size, 0, "the first person's drafts were wiped, not just hidden");
  await bob.add("notice", { text: "de bob" });
  assert.deepEqual(await new Outbox(st, "ana").list(), []);
});

test("a tampered slot is dropped, not sent", async () => {
  const st = memoryStore();
  const ob = new Outbox(st, "ana");
  const d = await ob.add("notice", note);
  const slot = st.raw.get(`slot:${d.id}`);
  slot.data[0] ^= 0xff;
  assert.deepEqual(await ob.list(), []);
  assert.ok(!st.raw.has(`slot:${d.id}`));
});

test("old drafts are dropped instead of going out as new, and the outbox is bounded", async () => {
  let t = 1_000_000;
  const ob = new Outbox(memoryStore(), "ana", () => t);
  await ob.add("notice", note);
  t += MAX_AGE_MS + 1;
  assert.deepEqual(await ob.list(), []);
  for (let i = 0; i < MAX_DRAFTS; i++) await ob.add("notice", { text: String(i) });
  await assert.rejects(() => ob.add("notice", note), /full/);
});

test("it sends oldest first when back online, stops at the first network failure and keeps what was refused", async () => {
  let t = 1;
  const ob = new Outbox(memoryStore(), "ana", () => t++);
  await ob.add("notice", { text: "uno" }); await ob.add("ticket", { title: "dos" }); await ob.add("notice", { text: "tres" });
  const seen = [];
  let r = await ob.flush(async (d) => { seen.push(d.payload.text ?? d.payload.title); if (seen.length === 2) throw new TypeError("Failed to fetch"); }, isNetworkError);
  assert.deepEqual(seen, ["uno", "dos"]);
  assert.equal(r.sent, 1); assert.equal(r.offline, true);
  assert.equal((await ob.list()).length, 2, "what did not go out waits");
  r = await ob.flush(async (d) => { if (d.payload.title === "dos") throw Object.assign(new Error("400"), { status: 400 }); }, isNetworkError);
  assert.equal(r.sent, 1); assert.equal(r.stuck.length, 1); assert.equal(r.offline, false);
  assert.deepEqual((await ob.list()).map((d) => d.payload.title), ["dos"]);
});

test("an HTTP status is a refusal, anything else is a lost connection", () => {
  assert.equal(isNetworkError(new TypeError("Failed to fetch")), true);
  assert.equal(isNetworkError(Object.assign(new Error("x"), { status: 500 })), false);
});

test("base64 of a photo round-trips", () => {
  const bytes = new Uint8Array(70000).map((_, i) => i % 251);
  assert.deepEqual(fromB64(b64(bytes)), bytes);
});
