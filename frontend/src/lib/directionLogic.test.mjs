// Unit tests of the panel of direction logic (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { waitingHours, waitingParts, isStale, sortRows, leadsLine, attentionCount, enterHref } from "./directionLogic.ts";

const NOW = Date.parse("2026-12-07T12:00:00Z");
const ago = (h) => new Date(NOW - h * 3600_000).toISOString();
const row = (o) => ({ id: "x", name: "X", general: false, visibility: "open", leads: [], people: 1, agents: 1, work_in_progress: 0, pending_approvals: 0,
  oldest_pending_at: null, spent_month_usd: 0, certified: null, folder_path: "/Offices/X", needs_attention: false, ...o });

test("waiting time is counted in whole hours and never negative", () => {
  assert.equal(waitingHours(ago(5.9), NOW), 5);
  assert.equal(waitingHours(null, NOW), 0);
  assert.equal(waitingHours("nonsense", NOW), 0);
  assert.equal(waitingHours(ago(-3), NOW), 0);
});

test("waitingParts picks the unit a person reads", () => {
  assert.deepEqual(waitingParts(ago(0.2), NOW), { unit: "lt1h", n: 0 });
  assert.deepEqual(waitingParts(ago(7), NOW), { unit: "hours", n: 7 });
  assert.deepEqual(waitingParts(ago(47), NOW), { unit: "hours", n: 47 });
  assert.deepEqual(waitingParts(ago(75), NOW), { unit: "days", n: 3 });
});

test("an approval waiting a day or more is stale", () => {
  assert.equal(isStale(ago(23), NOW), false);
  assert.equal(isStale(ago(24), NOW), true);
  assert.equal(isStale(null, NOW), false);
});

test("sorted by attention: the longest wait first, then more approvals, then quiet ones with General first", () => {
  const rows = [
    row({ id: "q", name: "Zeta" }),
    row({ id: "g", name: "General", general: true }),
    row({ id: "a", name: "A", needs_attention: true, pending_approvals: 1, oldest_pending_at: ago(2) }),
    row({ id: "b", name: "B", needs_attention: true, pending_approvals: 1, oldest_pending_at: ago(50) }),
    row({ id: "c", name: "C", needs_attention: true, pending_approvals: 4, oldest_pending_at: ago(2) }),
    row({ id: "p", name: "Alfa" }),
  ];
  assert.deepEqual(sortRows(rows, "attention", NOW).map((r) => r.id), ["b", "c", "a", "g", "p", "q"]);
  assert.deepEqual(sortRows(rows, "name", NOW).map((r) => r.id), ["g", "a", "p", "b", "c", "q"]);
  assert.equal(rows[0].id, "q", "the input is not changed");
});

test("leads line, attention count and the way in", () => {
  assert.equal(leadsLine(row({ leads: [{ user_id: "1", name: "Marta Soto" }, { user_id: "2", name: "Rodrigo" }] })), "Marta Soto, Rodrigo");
  assert.equal(leadsLine(row()), "");
  assert.equal(attentionCount([row({ needs_attention: true }), row(), row({ needs_attention: true })]), 2);
  assert.equal(enterHref({ id: "general", general: true }), "/");
  assert.equal(enterHref({ id: "ventas y co", general: false }), "/d/ventas%20y%20co");
});
