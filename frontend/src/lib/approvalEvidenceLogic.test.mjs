// Unit tests of the approval card evidence: recipient history and draft diff (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { agoOf, draftDiff, hasNewRecipient, historyLine, recipientHistoryOf, wordDiff } from "./approvalEvidenceLogic.ts";

const NOW = Date.parse("2026-11-30T12:00:00Z");
const daysAgo = (d) => new Date(NOW - d * 86_400_000).toISOString();

test("recipientHistoryOf reads the server field and ignores garbage", () => {
  assert.deepEqual(recipientHistoryOf(undefined), []);
  assert.deepEqual(recipientHistoryOf({ recipient_history: "x" }), []);
  const h = recipientHistoryOf({ recipient_history: [{ address: "a@b.com", approved_count: 4, last_at: "2026-11-27T00:00:00Z" }, null, { address: "" }, { address: "c@d.com", approved_count: "x" }] });
  assert.deepEqual(h, [{ address: "a@b.com", approved_count: 4, last_at: "2026-11-27T00:00:00Z" }, { address: "c@d.com", approved_count: 0, last_at: null }]);
});

test("agoOf counts whole days and tolerates a missing or bad date", () => {
  assert.equal(agoOf(null, NOW), null);
  assert.equal(agoOf("nope", NOW), null);
  assert.deepEqual(agoOf(daysAgo(0.2), NOW), { key: "appr.hist.ago.today", vars: {} });
  assert.deepEqual(agoOf(daysAgo(1.5), NOW), { key: "appr.hist.ago.day", vars: {} });
  assert.deepEqual(agoOf(daysAgo(3.2), NOW), { key: "appr.hist.ago.days", vars: { d: 3 } });
  assert.deepEqual(agoOf(new Date(NOW + 5000).toISOString(), NOW), { key: "appr.hist.ago.today", vars: {} }); // clock skew
});

test("historyLine: first time is a caution, known addresses count sends", () => {
  const first = historyLine({ address: "n@x.com", approved_count: 0, last_at: null }, NOW);
  assert.equal(first.tone, "new");
  assert.equal(first.key, "appr.hist.first");
  const one = historyLine({ address: "a@x.com", approved_count: 1, last_at: daysAgo(2) }, NOW);
  assert.deepEqual([one.tone, one.key, one.vars.n, one.ago.vars.d], ["known", "appr.hist.one", 1, 2]);
  const many = historyLine({ address: "a@x.com", approved_count: 4, last_at: daysAgo(3) }, NOW);
  assert.deepEqual([many.key, many.vars.n, many.ago.key], ["appr.hist.many", 4, "appr.hist.ago.days"]);
  assert.equal(hasNewRecipient([{ address: "a", approved_count: 2, last_at: null }]), false);
  assert.equal(hasNewRecipient([{ address: "a", approved_count: 2, last_at: null }, { address: "b", approved_count: 0, last_at: null }]), true);
});

const join = (parts, ...ops) => parts.filter((p) => ops.includes(p.op)).map((p) => p.text).join("");

test("wordDiff marks additions and removals and reconstructs both texts", () => {
  const prev = "Hola Laura, te envio la cotizacion de 500 dolares.";
  const next = "Hola Laura, te envio la cotizacion de 450 dolares. Saludos";
  const d = wordDiff(prev, next);
  assert.equal(join(d, "eq", "del"), prev);
  assert.equal(join(d, "eq", "add"), next);
  assert.deepEqual(d.filter((p) => p.op === "del").map((p) => p.text), ["500"]);
  assert.deepEqual(d.filter((p) => p.op === "add").map((p) => p.text), ["450", " Saludos"]);
});

test("wordDiff edge cases: equal, empty sides, total rewrite, huge input", () => {
  assert.deepEqual(wordDiff("igual", "igual"), [{ op: "eq", text: "igual" }]);
  assert.deepEqual(wordDiff("", ""), []);
  assert.deepEqual(wordDiff("", "nuevo texto"), [{ op: "add", text: "nuevo texto" }]);
  assert.deepEqual(wordDiff("viejo texto", ""), [{ op: "del", text: "viejo texto" }]);
  const r = wordDiff("uno dos", "tres cuatro");
  assert.equal(join(r, "eq", "del"), "uno dos");
  assert.equal(join(r, "eq", "add"), "tres cuatro");
  const big1 = Array.from({ length: 3000 }, (_, i) => `a${i}`).join(" ");
  const big2 = Array.from({ length: 3000 }, (_, i) => `b${i}`).join(" ");
  const b = wordDiff(big1, big2);
  assert.equal(join(b, "eq", "del"), big1);
  assert.equal(join(b, "eq", "add"), big2);
});

test("draftDiff lists only the changed fields, ignoring whitespace-only changes", () => {
  const orig = { to: "a@x.com", subject: "Hola", body: "Texto uno\nTexto dos" };
  assert.deepEqual(draftDiff(orig, { ...orig }), []);
  assert.deepEqual(draftDiff(orig, { ...orig, body: "Texto uno\n\nTexto  dos " }), []);
  const d = draftDiff(orig, { to: "a@x.com, b@x.com", subject: "Hola", body: "Texto uno\nTexto tres" });
  assert.deepEqual(d.map((x) => x.field), ["to", "body"]);
  assert.deepEqual(d[1].parts.filter((p) => p.op !== "eq").map((p) => [p.op, p.text]), [["del", "dos"], ["add", "tres"]]);
});
