// Unit tests of the company-rules form logic (run: npm run test:unit).
import { test } from "node:test";
import assert from "node:assert/strict";
import { toDraft, toBody, validate, preview, parseAmount, nextTier, isDirty, fmtAmount } from "./policyRulesLogic.ts";

const view = (o = {}) => ({ approval_amount_usd: 500, always_approve: ["send_email"], enforced: true, baseline: [], governance: {
  amount_tiers: [{ amount_above: 1000, role: "admin" }, { amount_above: 50, role: "owner", action: "pay_*" }], limits: [{ id: "a" }], deny_actions: ["delete_*"], ...o } });

test("parseAmount accepts digits with one dot or comma", () => {
  assert.equal(parseAmount("1500"), 1500); assert.equal(parseAmount("12,5"), 12.5);
  assert.ok(Number.isNaN(parseAmount(""))); assert.ok(Number.isNaN(parseAmount("-3"))); assert.ok(Number.isNaN(parseAmount("1e3")));
});

test("action-scoped tiers stay out of the form, but toBody restores them and the untouched fields", () => {
  const v = view(); const d = toDraft(v);
  assert.equal(d.tiers.length, 1);
  d.tiers.push({ amount: "5000", role: "owner" });
  const b = toBody(d, v);
  assert.equal(b.approval_amount_usd, 500);
  assert.deepEqual(b.governance.amount_tiers.map((t) => t.amount_above), [1000, 5000, 50]);
  assert.deepEqual(b.governance.deny_actions, ["delete_*"]); assert.equal(b.governance.limits.length, 1);
});

test("validation: increasing amounts, valid roles, roles never go down", () => {
  const v = view(); const d = toDraft(v);
  assert.deepEqual(validate(d, v), []);
  d.tiers.push({ amount: "1000", role: "owner" });
  assert.equal(validate(d, v)[0].key, "adm.rules.err.tierOrder");
  d.tiers[1] = { amount: "2000", role: "member" };
  assert.equal(validate(d, v)[0].key, "adm.rules.err.tierRole");
  d.tiers = [{ amount: "100", role: "owner" }, { amount: "900", role: "admin" }];
  assert.equal(validate(d, v)[0].key, "adm.rules.err.tierRoleDown");
  d.tiers = [{ amount: "abc", role: "admin" }];
  assert.equal(validate(d, v)[0].key, "adm.rules.err.tierAmount");
  d.tiers = []; d.threshold = "-5";
  assert.equal(validate(d, v)[0].key, "adm.rules.err.threshold");
});

test("double approval needs something to trigger it", () => {
  const v = view(); const d = toDraft(v);
  d.dualOn = true;
  assert.equal(validate(d, v)[0].key, "adm.rules.err.dualEmpty");
  d.dualAmount = "10000";
  assert.deepEqual(validate(d, v), []);
  assert.equal(toBody(d, v).governance.dual_approval.amount_above, 10000);
  d.dualOn = false;
  assert.equal("dual_approval" in toBody(d, v).governance, false);
});

test("empty rules give an empty governance and a 'no threshold' sentence", () => {
  const v = { approval_amount_usd: 0, always_approve: [], governance: {}, enforced: false, baseline: [] };
  const d = toDraft(v);
  const b = toBody(d, v);
  assert.equal(b.approval_amount_usd, 0); assert.deepEqual(b.governance, {});
  assert.deepEqual(preview(d, v).map((l) => l.key), ["adm.rules.pv.noThreshold"]);
});

test("preview lists threshold, sorted tiers, switches and the untouched extras", () => {
  const v = view(); const d = toDraft(v);
  d.tiers.unshift({ amount: "200", role: "admin" }); d.newRecipient = true; d.noSelfApproval = true;
  const p = preview(d, v);
  assert.deepEqual(p.map((l) => l.key), ["adm.rules.pv.threshold", "adm.rules.pv.tierAdmin", "adm.rules.pv.tierAdmin", "adm.rules.pv.newRecipient", "adm.rules.pv.noSelf", "adm.rules.pv.extra"]);
  assert.equal(p[1].vars.amount, "200");
  assert.equal(p.at(-1).vars.n, 4);
});

test("nextTier and isDirty", () => {
  const d = toDraft(view());
  assert.equal(nextTier(d).amount, "2000");
  assert.equal(isDirty(d, toDraft(view())), false);
  assert.equal(isDirty({ ...d, newRecipient: true }, d), true);
});

test("amounts read as the person writes numbers", () => {
  assert.equal(fmtAmount(5000, "es"), "5.000");
  assert.equal(fmtAmount(5000, "en"), "5,000");
  assert.equal(fmtAmount(20000.5, "pt"), "20.000,5");
});
