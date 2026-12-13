import test from "node:test";
import assert from "node:assert/strict";
import { policyProblem, daysText, stateTone, hasDue, inheritedFrom } from "./docRetentionLogic.ts";

test("a policy needs a type and at least one number", () => {
  assert.equal(policyProblem({ office_id: "", type_id: "", retain_days: "365", max_days: "" }), "docret.err.type");
  assert.equal(policyProblem({ office_id: "", type_id: "t", retain_days: "0", max_days: "0" }), "docret.err.empty");
  assert.equal(policyProblem({ office_id: "", type_id: "t", retain_days: "-1", max_days: "" }), "docret.err.days");
  assert.equal(policyProblem({ office_id: "", type_id: "t", retain_days: "1.5", max_days: "" }), "docret.err.days");
  assert.equal(policyProblem({ office_id: "", type_id: "t", retain_days: "365", max_days: "" }), "");
  assert.equal(policyProblem({ office_id: "ventas", type_id: "t", retain_days: "", max_days: "90" }), "");
});

test("keeping longer than the privacy limit is a conflict that would delete nothing", () => {
  assert.equal(policyProblem({ office_id: "", type_id: "t", retain_days: "365", max_days: "90" }), "docret.err.conflict");
  assert.equal(policyProblem({ office_id: "", type_id: "t", retain_days: "90", max_days: "90" }), "");
});

test("days read as years and months when they are round", () => {
  assert.deepEqual(daysText(365), { key: "docret.unit.year", n: 1 });
  assert.deepEqual(daysText(730), { key: "docret.unit.years", n: 2 });
  assert.deepEqual(daysText(90), { key: "docret.unit.months", n: 3 });
  assert.deepEqual(daysText(45), { key: "docret.unit.days", n: 45 });
  assert.deepEqual(daysText(1), { key: "docret.unit.day", n: 1 });
});

test("states, due and inheritance", () => {
  assert.equal(stateTone("due"), "text-err");
  assert.equal(stateTone("nope"), "text-mute");
  assert.equal(hasDue({ due: 2 }), true);
  assert.equal(hasDue({ held: 3 }), false);
  assert.equal(hasDue(undefined), false);
  assert.equal(inheritedFrom(["", "ventas"], (id) => (id === "general" ? "General" : "Ventas")), "General › Ventas");
});
