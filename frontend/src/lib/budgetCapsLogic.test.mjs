import test from "node:test";
import assert from "node:assert/strict";
import { allowedModes, modeOf, parseExtra, periodSentence, validPeriod, parseAlerts, alertsText, alertsOf, canEditAlerts, DEFAULT_CAPS } from "./budgetCapsLogic.ts";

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

test("alert thresholds: sorted, unique, empty means the default, invalid is refused", () => {
  assert.deepEqual(parseAlerts("100, 50 80;80 %"), [50, 80, 100]);
  assert.deepEqual(parseAlerts(""), []);
  assert.deepEqual(parseAlerts("90%"), [90]);
  for (const bad of ["0", "301", "abc", "50,,x", "-5", "1,2,3,4,5,6,7,8,9", "12.5"]) assert.equal(parseAlerts(bad), null, bad);
  assert.equal(alertsText([50, 80]), "50, 80");
  assert.equal(alertsText(null), "");
});

test("alert thresholds of a cap come from its entry; the direction or the leader of its department edits them", () => {
  const c = caps({ alerts: { "department/d1": [50, 100] }, can_edit_all: false, managed_offices: ["d1"] });
  assert.deepEqual(alertsOf(c, "department", "d1"), [50, 100]);
  assert.deepEqual(alertsOf(c, "department", "d2"), []);
  assert.equal(canEditAlerts(c, "d1"), true);
  assert.equal(canEditAlerts(c, "d2"), false);
  assert.equal(canEditAlerts(caps({ can_edit_all: true }), ""), true);
});

test("an extra amount is a positive number", () => {
  assert.equal(parseExtra("12,5"), 12.5);
  assert.equal(parseExtra("0"), null);
  assert.equal(parseExtra("abc"), null);
});
