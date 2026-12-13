import test from "node:test";
import assert from "node:assert/strict";
import { chainOf, effectiveSla, slaProblem, hoursToDays, slaErrorKey } from "./approvalSlaLogic.ts";

const nodes = [{ id: "fin" }, { id: "cxp", parent_id: "fin" }, { id: "prov", parent_id: "cxp" }, { id: "ven" }];

test("chain goes up the tree", () => {
  assert.deepEqual(chainOf("prov", nodes), ["prov", "cxp", "fin"]);
  assert.deepEqual(chainOf("ven", nodes), ["ven"]);
});

test("nothing set means nothing applies", () => {
  assert.deepEqual(effectiveSla("prov", [], nodes), { level_hours: 0, remind_hours: 0, level_from: "-", remind_from: "-" });
});

test("the strictest wins and says where it comes from", () => {
  const plazos = [{ dept_id: "", level_hours: 48, remind_hours: 24 }, { dept_id: "fin", level_hours: 16, remind_hours: 8 }, { dept_id: "prov", level_hours: 24, remind_hours: 4 }];
  const e = effectiveSla("prov", plazos, nodes);
  assert.equal(e.level_hours, 16); assert.equal(e.level_from, "fin");
  assert.equal(e.remind_hours, 4); assert.equal(e.remind_from, "prov");
  const v = effectiveSla("ven", plazos, nodes);
  assert.deepEqual([v.level_hours, v.level_from], [48, ""]);
});

test("a reminder that no longer fits a stricter level shrinks inside it", () => {
  const plazos = [{ dept_id: "", level_hours: 48, remind_hours: 0 }, { dept_id: "fin", level_hours: 10, remind_hours: 0 }, { dept_id: "prov", level_hours: 100, remind_hours: 30 }];
  assert.equal(effectiveSla("prov", plazos, nodes).remind_hours, 5);
});

test("validation", () => {
  assert.equal(slaProblem("", ""), "sla.err.level");
  assert.equal(slaProblem("0", ""), "sla.err.level");
  assert.equal(slaProblem("721", ""), "sla.err.level");
  assert.equal(slaProblem("8.5", ""), "sla.err.level");
  assert.equal(slaProblem("24", "-1"), "sla.err.remind");
  assert.equal(slaProblem("24", "24"), "sla.err.remindLate");
  assert.equal(slaProblem("24", "8"), "");
  assert.equal(slaProblem("24", ""), "");
});

test("days and errors", () => {
  assert.equal(hoursToDays(12), 1.5);
  assert.equal(slaErrorKey(403), "sla.err.forbidden");
  assert.equal(slaErrorKey(500), undefined);
});
