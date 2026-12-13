import test from "node:test";
import assert from "node:assert/strict";
import { emptyPilot, pilotProblem, progressPct, daysKey, needsDecision, decisionsFor, extendProblem, endKey, endProblem, deletesData, DATA_HANDLINGS, isPct, defaultDirection, targetText } from "./pilotsLogic.ts";

const today = "2026-12-09";
const ok = () => ({ ...emptyPilot(), name: "Piloto de cotizaciones", sponsor_id: "u1", start_date: "2026-12-10", decision_date: "2027-01-20", offices: ["ventas"], participants: ["u2"],
  criteria: [{ name: "Casos", metric: "cases", direction: "gte", target: "40" }] });

test("a complete pilot has no problem", () => assert.equal(pilotProblem(ok(), today), ""));

test("each missing piece names its own problem", () => {
  const cases = [
    [{ name: " " }, "pilot.err.name"], [{ sponsor_id: "" }, "pilot.err.sponsor"], [{ decision_date: "" }, "pilot.err.dates"],
    [{ start_date: "2026-12-01" }, "pilot.err.startPast"], [{ decision_date: "2026-12-09" }, "pilot.err.decisionPast"],
    [{ start_date: "2026-12-20", decision_date: "2026-12-15" }, "pilot.err.order"], [{ decision_date: "2026-12-14" }, "pilot.err.tooShort"],
    [{ decision_date: "2027-07-01" }, "pilot.err.tooLong"], [{ offices: [] }, "pilot.err.offices"], [{ participants: [] }, "pilot.err.people"],
    [{ budget_usd: "-3" }, "pilot.err.budget"], [{ criteria: [] }, "pilot.err.criteria"],
  ];
  for (const [patch, key] of cases) assert.equal(pilotProblem({ ...ok(), ...patch }, today), key, key);
  assert.equal(pilotProblem({ ...ok(), criteria: [{ name: "", metric: "cases", direction: "gte", target: "4" }] }, today), "pilot.err.criterionName");
  assert.equal(pilotProblem({ ...ok(), criteria: [{ name: "Casos", metric: "cases", direction: "gte", target: "0" }] }, today), "pilot.err.target");
  assert.equal(pilotProblem({ ...ok(), criteria: [{ name: "Sin retocar", metric: "unattended_pct", direction: "gte", target: "150" }] }, today), "pilot.err.pct");
});

test("progress counts toward the target in the right direction", () => {
  assert.equal(progressPct(20, { direction: "gte", target: 40 }), 50);
  assert.equal(progressPct(80, { direction: "gte", target: 40 }), 100);
  assert.equal(progressPct(8, { direction: "lte", target: 10 }), 100);
  assert.equal(progressPct(15, { direction: "lte", target: 10 }), 50);
  assert.equal(progressPct(30, { direction: "lte", target: 10 }), 0);
  assert.equal(progressPct(null, { direction: "gte", target: 10 }), 0);
});

test("days left", () => {
  assert.deepEqual(daysKey(5), { key: "pilot.days.left", n: 5 });
  assert.deepEqual(daysKey(1), { key: "pilot.days.one", n: 1 });
  assert.deepEqual(daysKey(0), { key: "pilot.days.today", n: 0 });
  assert.deepEqual(daysKey(-3), { key: "pilot.days.over", n: 3 });
});

test("attention and decisions", () => {
  assert.equal(needsDecision({ status: "open", days_left: 14 }), true);
  assert.equal(needsDecision({ status: "open", days_left: 15 }), false);
  assert.equal(needsDecision({ status: "ended", days_left: -2 }), false);
  assert.deepEqual(decisionsFor({ can_decide: true, can_convert: false, extensions: 0 }), ["extend", "end"]);
  assert.deepEqual(decisionsFor({ can_decide: true, can_convert: true, extensions: 2 }), ["convert", "end"]);
  assert.deepEqual(decisionsFor({ can_decide: false, can_convert: false, extensions: 0 }), []);
});

test("an extension moves the date forward, never past 120 days", () => {
  assert.equal(extendProblem("2027-01-20", "2027-02-20", today), "");
  assert.equal(extendProblem("2027-01-20", "2027-01-20", today), "pilot.err.extendDate");
  assert.equal(extendProblem("2027-01-20", "2027-01-10", today), "pilot.err.extendDate");
  assert.equal(extendProblem("2027-01-20", "2027-09-01", today), "pilot.err.tooLong");
  assert.equal(extendProblem("2027-01-20", "", today), "pilot.err.dates");
});

test("units and directions", () => {
  assert.equal(isPct("exception_pct"), true);
  assert.equal(isPct("cases"), false);
  assert.equal(defaultDirection("exception_pct"), "lte");
  assert.equal(defaultDirection("cases"), "gte");
  assert.equal(targetText({ metric: "unattended_pct", direction: "gte", target: 70 }, "al menos", "como máximo"), "al menos 70%");
});

test("what was done with the data when the pilot ended", () => {
  const base = { held: false, already_pending: false, scheduled: false };
  assert.equal(endKey({ ...base, held: true }), "pilot.end.doneHeld");
  assert.equal(endKey({ ...base, error: "x" }), "pilot.end.doneManual");
  assert.equal(endKey({ ...base, already_pending: true }), "pilot.end.donePending");
  assert.equal(endKey({ ...base, scheduled: true }), "pilot.end.doneScheduled");
  assert.equal(endKey(base), "pilot.end.doneNone");
});

test("the default data handling keeps the data and only two options delete", () => {
  assert.equal(emptyPilot().data_handling, "keep_per_contract");
  assert.equal(DATA_HANDLINGS[0], "keep_per_contract");
  assert.equal(deletesData("keep_per_contract"), false);
  assert.equal(deletesData("delete"), true);
  assert.equal(deletesData("export_then_delete"), true);
});

test("ending with deletion needs the name typed and no blockers", () => {
  assert.equal(endProblem(null, ""), "");
  assert.equal(endProblem({ deletes: false, blockers: [] }, ""), "");
  assert.equal(endProblem({ deletes: true, blockers: ["paid_plan"] }, "Acme"), "pilot.end.blockedIntro");
  assert.equal(endProblem({ deletes: true, blockers: [] }, "  "), "pilot.end.typeName");
  assert.equal(endProblem({ deletes: true, blockers: [] }, "Acme"), "");
});
