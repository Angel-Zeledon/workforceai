// Unit tests of the department budget logic (run: node --test src/lib/departmentBudgetLogic.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { agentShare, barWidth, deptStatus, parseBudget } from "./departmentBudgetLogic.ts";

test("status follows the 80% warning and the 100% stop", () => {
  assert.equal(deptStatus({ limit_usd: 0, month_spend_usd: 50 }), "no_limit");
  assert.equal(deptStatus({ limit_usd: 100, month_spend_usd: 79.9 }), "ok");
  assert.equal(deptStatus({ limit_usd: 100, month_spend_usd: 80 }), "warning");
  assert.equal(deptStatus({ limit_usd: 100, month_spend_usd: 100 }), "over");
  assert.equal(deptStatus({ limit_usd: 100, month_spend_usd: 250 }), "over");
});

test("the bar never leaves its box", () => {
  assert.equal(barWidth({ limit_usd: 0, month_spend_usd: 5 }), 0);
  assert.equal(barWidth({ limit_usd: 100, month_spend_usd: 250 }), 100);
  assert.equal(barWidth({ limit_usd: 200, month_spend_usd: 50 }), 25);
});

test("an agent's share of its department", () => {
  assert.equal(agentShare(3, 12), 25);
  assert.equal(agentShare(3, 0), 0);
});

test("a typed budget: empty removes it, junk is refused", () => {
  assert.equal(parseBudget(""), 0);
  assert.equal(parseBudget(" 120,5 "), 120.5);
  assert.equal(parseBudget("-1"), null);
  assert.equal(parseBudget("abc"), null);
  assert.equal(parseBudget("99999999"), null);
});
