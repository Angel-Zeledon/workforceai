import test from "node:test";
import assert from "node:assert/strict";
import { parseMoney, moneyText, evenSplit, sum, planProblems, budgetErrorKey, fiscalMonths, spentPct, reopenProblem, invoiceTone, invoiceTotals } from "./annualBudgetLogic.ts";

test("money parsing accepts comma or point, rejects the rest", () => {
  assert.equal(parseMoney("1234,56"), 123456);
  assert.equal(parseMoney("1 000"), 100000);
  assert.equal(parseMoney(""), 0);
  assert.equal(parseMoney("-5"), null);
  assert.equal(parseMoney("1.234,56"), null);
  assert.equal(parseMoney("12.345"), null);
  assert.equal(moneyText(123450), "1234.50");
  assert.equal(moneyText(100000), "1000");
});

test("even split keeps the total and gives the remainder to the first months", () => {
  const m = evenSplit(1000);
  assert.equal(m.length, 12);
  assert.equal(sum(m), 1000);
  assert.deepEqual(m.slice(0, 5), [84, 84, 84, 84, 83]);
  assert.equal(sum(evenSplit(0)), 0);
});

const nodes = [{ id: "fin" }, { id: "cxp", parent_id: "fin" }, { id: "prov", parent_id: "cxp" }, { id: "ven" }];
const line = (dept_id, annual) => ({ dept_id, annual_cents: annual, months_cents: evenSplit(annual) });

test("a valid plan has no problems", () => {
  assert.deepEqual(planProblems(10000, [line("fin", 6000), line("cxp", 3000), line("ven", 4000)], nodes), []);
});

test("months above the annual amount", () => {
  const l = { dept_id: "ven", annual_cents: 100, months_cents: [60, 60, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] };
  assert.deepEqual(planProblems(1000, [l], nodes).map((p) => p.key), ["ab.err.months"]);
});

test("departments at the top add up to more than the total", () => {
  assert.deepEqual(planProblems(9000, [line("fin", 6000), line("ven", 4000)], nodes).map((p) => p.key), ["ab.err.total"]);
});

test("children are checked against the nearest ancestor that has a line (skipping one without)", () => {
  // prov hangs from cxp (no line) -> counts against fin
  const probs = planProblems(100000, [line("fin", 3000), line("prov", 4000)], nodes);
  assert.deepEqual(probs, [{ key: "ab.err.children", dept: "fin" }]);
  assert.deepEqual(planProblems(100000, [line("fin", 3000), line("prov", 3000)], nodes), []);
});

test("a child cannot exceed its parent in a month even when the year fits", () => {
  const parent = { dept_id: "fin", annual_cents: 1200, months_cents: [100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100] };
  const child = { dept_id: "cxp", annual_cents: 1200, months_cents: [1200, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] };
  assert.deepEqual(planProblems(5000, [parent, child], nodes).map((p) => p.key), ["ab.err.childMonth"]);
});

test("refusals in plain words", () => {
  assert.equal(budgetErrorKey(403, "forbidden", "approve"), "ab.err.sameApprover");
  assert.equal(budgetErrorKey(409, "conflict", "save"), "ab.err.approvedLocked");
  assert.equal(budgetErrorKey(403, "forbidden", "save"), "ab.err.forbidden");
  assert.equal(budgetErrorKey(500, undefined, "save"), undefined);
});

test("fiscal months, spent bar and reopen reason", () => {
  assert.deepEqual(fiscalMonths(11).slice(0, 4), [11, 12, 1, 2]);
  assert.equal(spentPct(50, 200), 25);
  assert.equal(spentPct(500, 200), 100);
  assert.equal(spentPct(0, 0), 0);
  assert.equal(reopenProblem("poco"), "ab.err.reason");
  assert.equal(reopenProblem("Cambio de alcance aprobado"), "");
});

test("invoices: tone and totals", () => {
  const list = [
    { status: "issued", overdue: true, total_cents: 100 }, { status: "issued", overdue: false, total_cents: 50 },
    { status: "paid", overdue: false, total_cents: 900 }, { status: "void", overdue: false, total_cents: 7 },
  ];
  assert.deepEqual(list.map(invoiceTone), ["err", "warn", "ok", "mute"]);
  assert.deepEqual(invoiceTotals(list), { open_cents: 150, overdue_cents: 100, overdue: 1 });
});
