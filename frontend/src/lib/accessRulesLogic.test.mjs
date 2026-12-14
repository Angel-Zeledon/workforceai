// Unit tests of the access rules (RBAC + ABAC) editor logic (run: npm run test:unit).
import { test } from "node:test";
import assert from "node:assert/strict";
import { toAccessDraft, toAccessRule, newAccessDraft, validateAccess, describeAccess } from "./policyRulesLogic.ts";
import { toDraft, toBody, validate, isDirty } from "./policyRulesLogic.ts";

const rule = { id: "no-contractor", effect: "deny", tool: "erp", when: { kinds: ["contractor"], classes: ["WRITE", "DESTRUCTIVE"], departments: ["fin"], branch: true, amount_above: 100, future_field: 1 } };

test("a rule round-trips and keeps what the form does not edit", () => {
  const back = toAccessRule(toAccessDraft(rule));
  assert.deepEqual(back, rule);
});

test("editing a field changes only that field", () => {
  const d = toAccessDraft(rule);
  d.kinds = ["contractor", "external"]; d.branch = false; d.amountAbove = "";
  const r = toAccessRule(d);
  assert.deepEqual(r.when.kinds, ["contractor", "external"]);
  assert.equal(r.when.branch, undefined);
  assert.equal(r.when.amount_above, undefined);
  assert.equal(r.when.future_field, 1);
});

test("a department of the agent is stored; without department, the branch and dept_of are dropped", () => {
  const d = toAccessDraft({ id: "a", effect: "deny", when: { departments: ["x"], dept_of: "agent" } });
  assert.equal(toAccessRule(d).when.dept_of, "agent");
  d.dept = ""; d.deptOf = "agent"; d.branch = true; d.classes = ["READ"];
  const r = toAccessRule(d);
  assert.equal(r.when.departments, undefined); assert.equal(r.when.branch, undefined); assert.equal(r.when.dept_of, undefined);
});

test("labels and external domains are lower-cased, split and de-duplicated", () => {
  const d = toAccessDraft({ id: "a", effect: "deny", tool: "mail" });
  d.labels = "PII, pii; Confidencial"; d.externalOf = "Acme.com, acme.com";
  const r = toAccessRule(d);
  assert.deepEqual(r.when.labels, ["pii", "confidencial"]); assert.deepEqual(r.when.recipient_not_in, ["acme.com"]);
});

test("validation: unique names, a valid amount, and no rule that would affect everything", () => {
  const a = toAccessDraft({ id: "a", effect: "deny", tool: "x" });
  assert.deepEqual(validateAccess([a]), []);
  assert.equal(validateAccess([a, { ...a }])[0].key, "acc.err.id");
  assert.equal(validateAccess([{ ...a, amountAbove: "12x" }])[0].key, "acc.err.amount");
  const broad = toAccessDraft({ id: "b", effect: "deny" });
  assert.equal(validateAccess([broad])[0].key, "acc.err.broad");
  broad.kinds = ["contractor"];
  assert.deepEqual(validateAccess([broad]), []);
});

test("new rules get a free name and ask for approval (the safe default)", () => {
  const a = newAccessDraft([]);
  assert.equal(a.effect, "require_approval");
  assert.notEqual(newAccessDraft([a]).id, a.id);
});

test("the sentence names who, what and where", () => {
  const s = describeAccess(toAccessDraft(rule), { dept: () => "Finanzas" });
  assert.equal(s.key, "acc.sentence.deny"); assert.equal(s.vars.where, "Finanzas +"); assert.equal(s.vars.who, "contractor");
});

test("the rules form carries access rules in the body and in the dirty check, and old companies are untouched", () => {
  const view = { approval_amount_usd: 0, always_approve: [], enforced: true, baseline: [], governance: { deny_actions: ["x"] } };
  const d = toDraft(view);
  assert.deepEqual(d.access, []);
  assert.equal(toBody(d, view).governance.access_rules, undefined);
  const d2 = { ...d, access: [toAccessDraft(rule)] };
  assert.ok(isDirty(d2, d));
  assert.deepEqual(toBody(d2, view).governance.access_rules, [rule]);
  assert.equal(toBody(d2, view).governance.deny_actions[0], "x");
  assert.ok(validate({ ...d2, access: [toAccessDraft({ id: "z", effect: "deny" })] }, view).some((i) => i.key === "acc.err.broad"));
});
