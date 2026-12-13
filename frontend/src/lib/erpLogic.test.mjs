import { test } from "node:test";
import assert from "node:assert/strict";
import { profileName, eventsOfProfile, erpConnections, conflictLines, sensitiveLines, writeLines } from "./erpLogic.ts";

const profiles = [{ id: "odoo", name: "Odoo", tools: [], events: [{ id: "invoice.overdue", category: "invoice" }, { id: "payment.received", category: "payment" }] }];

test("profile helpers", () => {
  assert.equal(profileName(profiles, "odoo"), "Odoo");
  assert.equal(profileName(profiles, undefined), "");
  assert.deepEqual(eventsOfProfile(profiles, "odoo"), ["invoice.overdue", "payment.received"]);
  assert.deepEqual(eventsOfProfile(profiles, "x"), []);
});

test("only connections with a profile feed ERP events", () => {
  const list = [{ id: "a", source: { profile: "odoo" } }, { id: "b", source: {} }, { id: "c" }];
  assert.deepEqual(erpConnections(list).map((c) => c.id), ["a"]);
});

test("report lines", () => {
  const r = { profile: "odoo", missing: [], lines: [
    { name: "post", kind: "write", critical: true, conflict: true },
    { name: "read", kind: "read", critical: false, conflict: false },
    { name: "pay", kind: "write", critical: true, conflict: false },
  ] };
  assert.deepEqual(conflictLines(r).map((l) => l.name), ["post"]);
  assert.deepEqual(sensitiveLines(r).map((l) => l.name), ["post", "pay"]);
  assert.deepEqual(writeLines(r).map((l) => l.name), ["post", "pay"]);
});
