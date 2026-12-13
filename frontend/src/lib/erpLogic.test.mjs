import { test } from "node:test";
import assert from "node:assert/strict";
import { profileName, eventsOfProfile, erpConnections, conflictLines, sensitiveLines, writeLines, changeTargets, isProfileChange, demotedList } from "./erpLogic.ts";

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

test("changing the profile of a saved connection", () => {
  const two = [...profiles, { id: "sap_s4hana", name: "SAP S/4HANA", tools: [], events: [] }];
  assert.deepEqual(changeTargets(two, "odoo").map((p) => p.id), ["", "sap_s4hana"]);
  assert.deepEqual(changeTargets(two, undefined).map((p) => p.id), ["odoo", "sap_s4hana"]);
  assert.equal(isProfileChange("odoo", "sap_s4hana"), true);
  assert.equal(isProfileChange("odoo", "odoo"), false);
  assert.equal(isProfileChange(undefined, ""), false);
  assert.equal(isProfileChange("odoo", ""), true);
  assert.equal(isProfileChange("odoo", null), false);
  assert.deepEqual(demotedList(["b", "a", "b"]), ["a", "b"]);
  assert.deepEqual(demotedList(undefined), []);
});

test("the profile change texts exist in every language", async () => {
  const { readFileSync } = await import("node:fs");
  for (const l of ["es", "en", "pt"]) {
    const c = JSON.parse(readFileSync(new URL(`./i18n/${l}.json`, import.meta.url), "utf8"));
    for (const k of ["erp.change.label", "erp.change.pick", "erp.change.go", "erp.change.ask", "erp.change.yes", "erp.change.demoted", "erp.change.done", "erp.err.change"]) assert.ok(c[k], `${l}: ${k}`);
  }
});
