import test from "node:test";
import assert from "node:assert/strict";
import {
  issueKey, reasonKey, expenseKey, statusTone, statusKey, parseAmount, whoProblem, parsePercent, toleranceBody, sortIssues, sortReasons,
  exceptionNoteProblem, periodOk, sortFindings, money, issueParams, posParams, roleKey, chainReasonKey, reasonDetailKey, expenseDetailKey, doubtKey, stepBandKey,
} from "./financeP2PLogic.ts";
import { isFinanceDept, visibleTabs, resolveDeptTab, DEPT_TABS, FINANCE_TABS } from "./departmentHomeLogic.ts";

test("amounts are read the way people write them", () => {
  assert.equal(parseAmount("1,250.50"), 1250.5);
  assert.equal(parseAmount("1.250,50"), 1250.5);
  assert.equal(parseAmount("$ 300"), 300);
  assert.equal(parseAmount("1,000"), 1000);
  assert.equal(parseAmount("12,5"), 12.5);
  assert.equal(parseAmount("0"), null);
  assert.equal(parseAmount("abc"), null);
  assert.equal(parseAmount("-5"), null);
});

test("«¿Quién aprobaría esto?» says what is missing before asking", () => {
  assert.equal(whoProblem("", "100"), "fp.who.err.type");
  assert.equal(whoProblem("compra", "nada"), "fp.who.err.amount");
  assert.equal(whoProblem("compra", "50,000"), "");
});

test("tolerances: percentages 0-100, amounts as numbers, nothing silently accepted", () => {
  assert.equal(parsePercent("2%"), 2);
  assert.equal(parsePercent("101"), null);
  assert.equal(parsePercent(""), null);
  const ok = toleranceBody({ pricePct: "2", priceAbs: "50", either: true, qtyPct: "0", taxAbs: "0.05", fxPct: "1" });
  assert.deepEqual(ok.default.price, { percent: 2, absolute: 50, either: true });
  assert.equal(ok.fx_percent, 1);
  assert.equal(toleranceBody({ pricePct: "x", priceAbs: "0", either: false, qtyPct: "0", taxAbs: "0", fxPct: "1" }), null);
  assert.equal(toleranceBody({ pricePct: "2", priceAbs: "abc", either: false, qtyPct: "0", taxAbs: "0", fxPct: "1" }), null);
  assert.ok(toleranceBody({ pricePct: "2", priceAbs: "", either: false, qtyPct: "0", taxAbs: "", fxPct: "1" }));
});

test("problems of the sheet: errors first, then by row; known codes have a translation", () => {
  const list = sortIssues([
    { severity: "warning", code: "shared_edge", row: 2, text: "" },
    { severity: "error", code: "overlap", row: 9, text: "" },
    { severity: "error", code: "gap", row: 3, text: "" },
  ]);
  assert.deepEqual(list.map((i) => i.row), [3, 9, 2]);
  assert.equal(issueKey("overlap"), "fp.issue.overlap");
  assert.equal(issueKey("something_new"), "");
});

test("blocked reasons come before tolerated ones; every code of the backend has a key", () => {
  const r = sortReasons([{ code: "a", text: "", status: "within_tolerance" }, { code: "b", text: "", status: "blocked" }, { code: "c", text: "", status: "matched" }]);
  assert.deepEqual(r.map((x) => x.code), ["b", "a", "c"]);
  for (const c of ["price_over", "qty_over_received", "duplicate_invoice", "currency_no_rate", "order_total_over"]) assert.ok(reasonKey(c));
  assert.equal(reasonKey("zzz"), "");
  assert.equal(statusTone("matched"), "ok");
  assert.equal(statusTone("within_tolerance"), "warn");
  assert.equal(statusTone("blocked"), "err");
  assert.equal(statusKey("blocked"), "fp.match.blocked");
});

test("an exception needs a real reason", () => {
  assert.equal(exceptionNoteProblem("ok"), "fp.exc.err.note");
  assert.equal(exceptionNoteProblem("          "), "fp.exc.err.note");
  assert.equal(exceptionNoteProblem("precio de lista nuevo"), "");
});

test("period of the pack", () => {
  for (const p of ["2026-11", "2026-Q4", "2026", " 2026-01 "]) assert.ok(periodOk(p), p);
  for (const p of ["2026-13", "nada", "2026-Q5", ""]) assert.ok(!periodOk(p), p);
});

test("expense findings: what breaks the policy first", () => {
  const f = sortFindings([
    { row: 2, person: "a", kind: "duplicate", severity: "review", amount: 1, message: "" },
    { row: 5, person: "a", kind: "over_day", severity: "block", amount: 1, message: "" },
  ]);
  assert.deepEqual(f.map((x) => x.kind), ["over_day", "duplicate"]);
  assert.ok(expenseKey("over_day") && expenseKey("photo_doubt"));
  assert.equal(expenseKey("zz"), "");
  assert.equal(money(1234.5, "MXN").endsWith("MXN"), true);
});

test("only finance and procurement departments get the purchase-to-pay tabs", () => {
  for (const n of ["Finanzas", "Compras", "Contabilidad", "Cuentas por pagar", "Tesorería", "Finance", "Procurement", "Accounting", "Suprimentos", "Adquisiciones"]) assert.ok(isFinanceDept(n), n);
  for (const n of ["Ventas", "Recursos Humanos", "Legal", "Key Accounts", "Marketing", ""]) assert.ok(!isFinanceDept(n), n);
  const lead = { can_manage: true, name: "Compras nacionales", general: false };
  assert.deepEqual(visibleTabs(lead, { admin: false }), [...DEPT_TABS, ...FINANCE_TABS]);
  assert.deepEqual(visibleTabs({ ...lead, name: "Ventas" }, { admin: false }), [...DEPT_TABS]);
  assert.deepEqual(visibleTabs({ ...lead, can_manage: false }, { admin: false }).filter((t) => FINANCE_TABS.includes(t)), []);
  assert.deepEqual(visibleTabs({ ...lead, general: true, name: "Finanzas" }, { admin: true }), DEPT_TABS.filter((k) => k !== "start")); // General: no purchase-to-pay tabs and no first week
  assert.equal(resolveDeptTab("autoridad"), "authority");
  assert.equal(resolveDeptTab("gastos"), "expenses");
  assert.equal(resolveDeptTab("purchases"), "purchases");
});

test("explanations are codes with values: the screens write the sentence, never the server", () => {
  assert.equal(issueKey("overlap", { unlimited: "1" }), "fp.issue.overlap_unlimited");
  assert.equal(issueKey("unknown_dept"), "fp.issue.unknown_dept");
  const p = issueParams({ kind: "compra", dept: "", currency: "MXN", to: "100" }, (k, d, c) => `${k}|${d}|${c}`);
  assert.equal(p.ctx, "compra||MXN");
  assert.equal(p.to, "100");
  assert.deepEqual(posParams({ "1": "x", "2": "y", file: "f" }), { a1: "x", a2: "y", file: "f" });
  assert.equal(roleKey("budget_owner"), "fp.role.budget_owner");
  assert.equal(roleKey("whatever"), "fp.role.other");
  assert.equal(stepBandKey({ level: 1, approver: { kind: "direction" }, min: 0, max: 0, unlimited: true }), "fp.who.band.up");
  assert.equal(chainReasonKey({ fallback: true, reason: "no_band", steps: [], compared: 0, amount: 1, currency: "MXN" }), "fp.who.reason.no_band");
  assert.equal(chainReasonKey({ fallback: false, steps: [], compared: 0, amount: 1, currency: "MXN" }), "");
  assert.equal(reasonDetailKey("price_over"), "fp.reason.price_over.d");
  assert.equal(reasonDetailKey("zzz"), "");
  assert.equal(expenseDetailKey("over_day"), "fp.exp.over_day.d");
  assert.equal(expenseDetailKey("photo_doubt"), "");
  assert.equal(doubtKey("no_date"), "fp.exp.doubt.no_date");
  assert.equal(doubtKey("zzz"), "");
});
