import test from "node:test";
import assert from "node:assert/strict";
import { visibleDepts, nextWin, allDone, progressPct, academyHref, valueText, statusTone, criteriaToDraft, unitKey } from "./deptStartLogic.ts";

const win = (id, done) => ({ id, n: id.slice(-1), title: id, in: "", out: "", academy: "", reviewer: "", done, files: [], prompt: "" });
const dept = (over = {}) => ({ office_id: "d1", name: "Legal", profession: "legal", available: true, wins: [win("legal.1", true), win("legal.2", false)], done_count: 1, total: 5, ...over });

test("a department waiting for its wave shows a notice, never steps", () => {
  const waiting = dept({ available: false, reason: "not_in_wave", wins: [] });
  assert.deepEqual(visibleDepts([waiting]).map((d) => d.office_id), ["d1"]);
  assert.equal(visibleDepts([waiting])[0].wins.length, 0);
});

test("a department with no type or no steps is not drawn", () => {
  assert.equal(visibleDepts([dept({ wins: [] }), dept({ available: false, wins: [] })]).length, 0);
});

test("the card opens on the first step still to do", () => {
  assert.equal(nextWin(dept()).id, "legal.2");
  assert.equal(nextWin(dept({ wins: [win("legal.1", true)] })), undefined);
  assert.equal(allDone(dept({ wins: [win("legal.1", true)] })), true);
  assert.equal(allDone(dept({ available: false, wins: [] })), false);
});

test("progress is bounded and safe with no steps", () => {
  assert.equal(progressPct(2, 5), 40);
  assert.equal(progressPct(9, 5), 100);
  assert.equal(progressPct(0, 0), 0);
});

test("the lesson link goes to the academy unit, or to the academy home when the id is odd", () => {
  assert.equal(academyHref("empleado/pedir-y-seguir/pide-bien"), "/capacitacion/empleado/pedir-y-seguir/pide-bien");
  assert.equal(academyHref(""), "/capacitacion");
  assert.equal(academyHref("a/b"), "/capacitacion");
});

test("no data is a dash, never a zero", () => {
  assert.equal(valueText({ value: null, unit: "pct" }, ""), "—");
  assert.equal(valueText({ value: 70, unit: "pct" }, ""), "70 %");
  assert.equal(valueText({ value: 4.5, unit: "hours" }, "h"), "4.5 h");
  assert.equal(unitKey("weird"), "ds.unit.count");
});

test("status tones", () => {
  assert.equal(statusTone("met"), "ok");
  assert.equal(statusTone("not_met"), "warn");
  assert.equal(statusTone("no_data"), "none");
});

test("pilot criteria are drafted only for the chosen departments, without repeats, at most eight", () => {
  const c = (id) => ({ id, name: `c${id}`, metric: "cases", direction: "gte", target: 3 });
  const defs = { departments: [
    { office_id: "a", name: "A", profession: "hr", criteria: [c(1), c(2)] },
    { office_id: "b", name: "B", profession: "hr", criteria: [c(1), c(3)] },
    { office_id: "z", name: "Z", profession: "hr", criteria: [c(9)] },
  ] };
  const out = criteriaToDraft(defs, ["a", "b"]);
  assert.deepEqual(out.map((x) => x.name), ["c1", "c2", "c3"]);
  assert.equal(out[0].target, "3");
  assert.equal(criteriaToDraft(defs, []).length, 0);
});
