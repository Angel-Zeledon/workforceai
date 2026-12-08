import test from "node:test";
import assert from "node:assert/strict";
import { allowedModes, modeOf, parseExtra, periodSentence, validPeriod, DEFAULT_CAPS } from "./budgetCapsLogic.ts";

const caps = (over = {}) => ({ ...DEFAULT_CAPS, ...over });

test("a cap without a row has the default mode: ask for approval", () => {
  assert.equal(modeOf(caps(), "department", "ventas"), "approve");
  assert.equal(modeOf(caps({ modes: { "department/ventas": "stop" } }), "department", "ventas"), "stop");
  assert.equal(modeOf(caps({ modes: { "department/ventas": "stop" } }), "agent", "ventas"), "approve");
});

test("the direction picks any mode, a leader only the same or a stricter one, others none", () => {
  assert.deepEqual(allowedModes(caps({ can_edit_all: true }), "department", "ventas", "ventas"), ["warn", "approve", "stop"]);
  const lead = caps({ managed_offices: ["ventas"] });
  assert.deepEqual(allowedModes(lead, "department", "ventas", "ventas"), ["approve", "stop"]);
  assert.deepEqual(allowedModes(caps({ managed_offices: ["ventas"], modes: { "department/ventas": "stop" } }), "department", "ventas", "ventas"), ["stop"]);
  assert.deepEqual(allowedModes(lead, "department", "legal", "legal"), []);
  assert.deepEqual(allowedModes(caps({ managed_offices: null }), "department", "ventas", "ventas"), []);
});

test("the period is named by month or by fiscal year with its start month", () => {
  assert.deepEqual(periodSentence({ kind: "monthly", start_month: 1 }), { key: "capmode.period.monthly" });
  assert.deepEqual(periodSentence({ kind: "fiscal_year", start_month: 4 }), { key: "capmode.period.fiscal", month: "apr" });
  assert.equal(validPeriod("fiscal_year", 13), false);
  assert.equal(validPeriod("fiscal_year", 7), true);
  assert.equal(validPeriod("monthly", 0), true);
});

test("an extra amount is a positive number", () => {
  assert.equal(parseExtra("12,5"), 12.5);
  assert.equal(parseExtra("0"), null);
  assert.equal(parseExtra("abc"), null);
});
