// Run: node --test src/lib/capabilitiesLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { decidedBy, groupItems, canToggle, nextMode, filterEntries, worstRisk, needsApproval } from "./capabilitiesLogic.ts";

const it = (kind, id, enabled, forbidden = false, by = "") => ({ kind, id, enabled, forbidden, by });

test("who decided", () => {
  assert.equal(decidedBy(""), "none");
  assert.equal(decidedBy("company"), "company");
  assert.equal(decidedBy("office:fin"), "office");
  assert.equal(decidedBy("agent"), "agent");
});

test("a locked item cannot be toggled; the others go off and back to the default", () => {
  assert.equal(canToggle(it("tool", "email", false, true, "company")), false);
  assert.equal(canToggle(it("tool", "email", true)), true);
  assert.equal(nextMode(it("skill", "a", true)), "off");
  assert.equal(nextMode(it("skill", "a", false)), "default");
});

test("items group by kind", () => {
  const g = groupItems([it("skill", "a", true), it("tool", "b", true), it("connection", "c", true), it("skill", "d", false)]);
  assert.deepEqual(g.skill.map((x) => x.id), ["a", "d"]);
  assert.equal(g.tool.length, 1);
  assert.equal(g.connection.length, 1);
});

test("catalog filter by text, profession and kind; the riskiest tool decides the warning", () => {
  const e = (id, name, professions, kind, tools = []) => ({ id, name, vendor: "", what: "", data: "", professions, kind, tools });
  const list = [e("a", "SAP", ["accounting"], "erp"), e("b", "Salesforce", ["sales"], "crm"), e("c", "DocuSign", ["legal"], "esign")];
  assert.deepEqual(filterEntries(list, "sap", "", "").map((x) => x.id), ["a"]);
  assert.deepEqual(filterEntries(list, "", "sales", "").map((x) => x.id), ["b"]);
  assert.deepEqual(filterEntries(list, "", "", "esign").map((x) => x.id), ["c"]);
  assert.equal(worstRisk([{ risk: "READ" }, { risk: "DESTRUCTIVE" }, { risk: "WRITE" }]), "DESTRUCTIVE");
  assert.equal(needsApproval("READ"), false);
  assert.equal(needsApproval("WRITE"), true);
});
