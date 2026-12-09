import test from "node:test";
import assert from "node:assert/strict";
import { draftIssue, emptyDraft, extStateKey, sortExt, usd } from "./extAgentsLogic.ts";

const ok = { ...emptyDraft("finanzas"), name: "Conciliador", platform: "Salesforce", endpoint_url: "https://agentes.empresa.com/a2a", purpose: "Concilia facturas de proveedores", data: ["financial"] };

test("registering needs a name, a platform, a department, a web address, a purpose and data", () => {
  assert.equal(draftIssue(ok), null);
  assert.equal(draftIssue({ ...ok, name: " " }), "name");
  assert.equal(draftIssue({ ...ok, platform: "" }), "platform");
  assert.equal(draftIssue({ ...ok, office_id: "" }), "office");
  assert.equal(draftIssue({ ...ok, endpoint_url: "ftp://x" }), "url");
  assert.equal(draftIssue({ ...ok, purpose: "corto" }), "purpose");
  assert.equal(draftIssue({ ...ok, data: [] }), "data");
});

test("a stopped or paused agent shows that before its ficha", () => {
  assert.equal(extStateKey({ killed: true, paused: true, status: "approved" }), "ext.state.killed");
  assert.equal(extStateKey({ killed: false, paused: true, status: "approved" }), "ext.state.paused");
  assert.equal(extStateKey({ killed: false, paused: false, status: "approved" }), "ext.state.working");
  assert.equal(extStateKey({ killed: false, paused: false, status: "returned" }), "ext.state.returned");
  assert.equal(extStateKey({ killed: false, paused: false, status: "review" }), "ext.state.review");
});

test("what waits for a decision comes first", () => {
  const a = (n, o, d, p) => ({ name: n, office_name: o, can_decide: d, pending_calls: p });
  const out = sortExt([a("b", "Ventas", false, 0), a("a", "Legal", false, 2), a("c", "Zeta", true, 0)]);
  assert.deepEqual(out.map((x) => x.name), ["c", "a", "b"]);
  assert.equal(usd(1.5), "$1.50");
});
