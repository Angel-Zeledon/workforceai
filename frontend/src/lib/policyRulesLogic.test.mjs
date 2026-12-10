// Unit tests of the company-rules form logic (run: npm run test:unit).
import { test } from "node:test";
import assert from "node:assert/strict";
import { toDraft, toBody, validate, preview, parseAmount, parseHours, nextTier, isDirty, fmtAmount } from "./policyRulesLogic.ts";

const view = (o = {}) => ({ approval_amount_usd: 500, always_approve: ["send_email"], enforced: true, baseline: [], governance: {
  amount_tiers: [{ amount_above: 1000, approver: { kind: "dept_lead" } }, { amount_above: 50, role: "owner", action: "pay_*" }], limits: [{ id: "a" }], deny_actions: ["delete_*"], ...o } });
const tier = (o = {}) => ({ amount: "5000", kind: "direction", ref: "", currency: "", commitment: "", hours: "", role: "", ...o });

test("parseAmount accepts digits with one dot or comma", () => {
  assert.equal(parseAmount("1500"), 1500); assert.equal(parseAmount("12,5"), 12.5);
  assert.ok(Number.isNaN(parseAmount(""))); assert.ok(Number.isNaN(parseAmount("-3"))); assert.ok(Number.isNaN(parseAmount("1e3")));
});

test("parseHours: empty is the default, otherwise whole hours from 1 to 240", () => {
  assert.equal(parseHours(""), 0); assert.equal(parseHours("24"), 24);
  assert.ok(Number.isNaN(parseHours("0"))); assert.ok(Number.isNaN(parseHours("241"))); assert.ok(Number.isNaN(parseHours("1.5")));
});

test("action-scoped tiers stay out of the form, but toBody restores them and the untouched fields", () => {
  const v = view(); const d = toDraft(v);
  assert.equal(d.tiers.length, 1);
  assert.equal(d.tiers[0].kind, "dept_lead");
  d.tiers.push(tier({ amount: "5000", kind: "direction" }));
  const b = toBody(d, v);
  assert.equal(b.approval_amount_usd, 500);
  assert.deepEqual(b.governance.amount_tiers.map((t) => t.amount_above), [1000, 5000, 50]);
  assert.deepEqual(b.governance.amount_tiers[1].approver, { kind: "direction" });
  assert.deepEqual(b.governance.deny_actions, ["delete_*"]); assert.equal(b.governance.limits.length, 1);
});

test("a rule written with a platform role reads as «la dirección» and keeps its role", () => {
  const v = view({ amount_tiers: [{ amount_above: 100, role: "admin" }] });
  const d = toDraft(v);
  assert.equal(d.tiers[0].kind, "direction");
  assert.equal(toBody(d, v).governance.amount_tiers[0].role, "admin");
});

test("validation: a business approver is mandatory, person and position need a reference, amounts go up per currency", () => {
  const v = view(); const d = toDraft(v);
  assert.deepEqual(validate(d, v), []);
  d.tiers = [tier({ amount: "abc" })];
  assert.equal(validate(d, v)[0].key, "adm.rules.err.tierAmount");
  d.tiers = [tier({ kind: "" })];
  assert.equal(validate(d, v)[0].key, "doa.err.approver");
  d.tiers = [tier({ kind: "person" })];
  assert.equal(validate(d, v)[0].key, "doa.err.person");
  d.tiers = [tier({ kind: "position" })];
  assert.equal(validate(d, v)[0].key, "doa.err.position");
  d.tiers = [tier({ amount: "1000" }), tier({ amount: "1000", kind: "budget_owner" })];
  assert.equal(validate(d, v)[0].key, "adm.rules.err.tierOrder");
  // the same amount in another currency or for another commitment is a different tier
  d.tiers = [tier({ amount: "1000" }), tier({ amount: "1000", currency: "mxn" }), tier({ amount: "1000", commitment: "payment" })];
  assert.deepEqual(validate(d, v), []);
  d.tiers = [tier({ currency: "DOLLARS" })];
  assert.equal(validate(d, v)[0].key, "doa.err.currency");
  d.tiers = [tier({ hours: "500" })];
  assert.equal(validate(d, v)[0].key, "doa.err.hours");
  d.tiers = []; d.threshold = "-5";
  assert.equal(validate(d, v)[0].key, "adm.rules.err.threshold");
});

test("currency, commitment and deadline travel to the server and come back", () => {
  const v = view(); const d = toDraft(v);
  d.currency = "mxn"; d.hours = "48";
  d.tiers.push(tier({ amount: "9000", kind: "person", ref: "u_marta", currency: "usd", commitment: "contract", hours: "12" }));
  const b = toBody(d, v);
  assert.equal(b.governance.currency, "MXN"); assert.equal(b.governance.deadline_hours, 48);
  const t = b.governance.amount_tiers[1];
  assert.deepEqual(t.approver, { kind: "person", ref: "u_marta" });
  assert.equal(t.currency, "USD"); assert.equal(t.commitment, "contract"); assert.equal(t.deadline_hours, 12);
  const back = toDraft({ ...v, governance: b.governance });
  assert.equal(back.currency, "MXN"); assert.equal(back.hours, "48"); assert.equal(back.tiers[1].ref, "u_marta");
});

test("«el que pide no aprueba» is on unless the direction allows it, and the old flag is dropped", () => {
  const v = view({ forbid_self_approval: true });
  const d = toDraft(v);
  assert.equal(d.selfOk, false);
  assert.equal("forbid_self_approval" in toBody(d, v).governance, false);
  assert.equal("allow_self_approval" in toBody(d, v).governance, false);
  d.selfOk = true;
  assert.equal(toBody(d, v).governance.allow_self_approval, true);
  assert.equal(toDraft(view({ allow_self_approval: true })).selfOk, true);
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

test("empty rules give an empty governance and the default sentences", () => {
  const v = { approval_amount_usd: 0, always_approve: [], governance: {}, enforced: false, baseline: [] };
  const d = toDraft(v);
  const b = toBody(d, v);
  assert.equal(b.approval_amount_usd, 0); assert.deepEqual(b.governance, {});
  assert.deepEqual(preview(d, v).map((l) => l.key), ["adm.rules.pv.noThreshold", "pricing.pv.tier", "pricing.pv.tier", "pricing.pv.tier", "pricing.pv.margin", "pricing.pv.sod.block", "doa.pv.noSelf", "doa.pv.escalation"]);
  assert.equal(preview(d, v).at(-1).vars.hours, 24);
});

test("preview lists threshold, sorted tiers with who approves, the switches and the untouched extras", () => {
  const v = view(); const d = toDraft(v);
  d.tiers.unshift(tier({ amount: "200", kind: "budget_owner" })); d.newRecipient = true; d.selfOk = true;
  const p = preview(d, v);
  assert.deepEqual(p.map((l) => l.key), ["adm.rules.pv.threshold", "doa.pv.tier", "doa.pv.tier", "pricing.pv.tier", "pricing.pv.tier", "pricing.pv.tier", "pricing.pv.margin", "pricing.pv.sod.block", "adm.rules.pv.newRecipient", "doa.pv.selfOk", "doa.pv.escalation", "adm.rules.pv.extra"]);
  assert.equal(p[1].vars.amount, "200"); assert.equal(p[1].vars.kind, "budget_owner"); assert.equal(p[1].vars.currency, "USD");
  assert.equal(p[1].vars.hours, 24);
  assert.equal(p.at(-1).vars.n, 4);
});

test("preview names the person and uses the tier's own deadline", () => {
  const v = view({ amount_tiers: [] }); const d = toDraft(v);
  d.tiers.push(tier({ kind: "person", ref: "u_marta", hours: "8", commitment: "payment" }));
  const p = preview(d, v, "es", (_k, r) => (r === "u_marta" ? "Marta Soto" : r));
  const l = p.find((x) => x.key === "doa.pv.tierKind");
  assert.equal(l.vars.ref, "Marta Soto"); assert.equal(l.vars.hours, 8); assert.equal(l.vars.commitment, "payment");
});

test("nextTier and isDirty", () => {
  const d = toDraft(view());
  const n = nextTier(d);
  assert.equal(n.amount, "2000"); assert.equal(n.kind, "direction");
  assert.equal(nextTier(toDraft(view({ amount_tiers: [] }))).kind, "budget_owner");
  assert.equal(isDirty(d, toDraft(view())), false);
  assert.equal(isDirty({ ...d, newRecipient: true }, d), true);
});

test("amounts read as the person writes numbers", () => {
  assert.equal(fmtAmount(5000, "es"), "5.000");
  assert.equal(fmtAmount(5000, "en"), "5,000");
  assert.equal(fmtAmount(20000.5, "pt"), "20.000,5");
});

test("discount tiers and margin: defaults are not stored, changes are, and the form validates them", () => {
  const v = view();
  const d = toDraft(v);
  assert.deepEqual(d.discounts.map((x) => x.pct), ["10", "20", "30"]); assert.equal(d.minMargin, ""); assert.equal(d.sod, "block");
  const same = toBody(d, v).governance;
  assert.equal(same.pricing, undefined); assert.equal(same.segregation, undefined);
  d.discounts[0].pct = "5"; d.minMargin = "25"; d.sod = "second_approver";
  const g = toBody(d, v).governance;
  assert.deepEqual(g.pricing.discount_tiers.map((t) => t.discount_above), [5, 20, 30]);
  assert.equal(g.pricing.min_margin_pct, 25); assert.equal(g.segregation.mode, "second_approver");
  const back = toDraft({ ...v, governance: g });
  assert.equal(back.discounts[0].pct, "5"); assert.equal(back.minMargin, "25"); assert.equal(back.sod, "second_approver");
  assert.deepEqual(validate(back, v), []);
  back.discounts[1].pct = "4"; assert.ok(validate(back, v).some((i) => i.key === "pricing.err.order"));
  back.discounts[1].pct = "150"; assert.ok(validate(back, v).some((i) => i.key === "pricing.err.pct"));
  back.discounts[1].pct = "20"; back.minMargin = "abc"; assert.ok(validate(back, v).some((i) => i.key === "pricing.err.margin"));
});

test("pricing: the margin approver written by the server is carried over, and the preview tells the rules", () => {
  const v = view({ pricing: { margin_approver: { kind: "direction" } } });
  const d = toDraft(v); d.minMargin = "12,5";
  assert.deepEqual(toBody(d, v).governance.pricing, { margin_approver: { kind: "direction" }, min_margin_pct: 12.5 });
  const keys = preview(d, v).map((l) => l.key);
  assert.ok(keys.includes("pricing.pv.tier") && keys.includes("pricing.pv.margin") && keys.includes("pricing.pv.sod.block"));
  d.pricingOff = true;
  assert.ok(preview(d, v).some((l) => l.key === "pricing.pv.off"));
  assert.equal(toBody(d, v).governance.pricing.off, true);
});
