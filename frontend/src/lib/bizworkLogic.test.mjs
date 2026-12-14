// Unit tests of the Marketing and Dirección helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { categoryKey, confidenceKey, editorialKey, escalationKey, groupByDate, krProgressLabel, nextStates, ragKey, readyForApproval, sortFindings, sortLines, verdictKey } from "./bizworkLogic.ts";

test("blocking findings come first and keep their order", () => {
  const out = sortFindings([{ sentence: "a", blocking: false }, { sentence: "b", blocking: true }, { sentence: "c", blocking: false }, { sentence: "d", blocking: true }]);
  assert.deepEqual(out.map((f) => f.sentence), ["b", "d", "a", "c"]);
});

test("verdict, rag, editorial, confidence and category labels fall back safely", () => {
  assert.equal(verdictKey("needs_legal"), "bizwork.verdict.needsLegal");
  assert.equal(verdictKey("weird"), "bizwork.verdict.unsupported");
  assert.equal(ragKey("red"), "bizwork.rag.red");
  assert.equal(editorialKey("aprobado"), "bizwork.edit.approved");
  assert.equal(confidenceKey(undefined), "bizwork.conf.none");
  assert.equal(categoryKey("riesgo_legal"), "bizwork.cat.legal");
  assert.equal(categoryKey("x"), "bizwork.cat.other");
});

test("escalation keys", () => {
  assert.equal(escalationKey("legal"), "bizwork.esc.legal");
  assert.equal(escalationKey("vocero"), "bizwork.esc.spokesperson");
  assert.equal(escalationKey(undefined), null);
});

test("a piece goes to approval only with no blocking claim", () => {
  assert.equal(readyForApproval(0, 3), true);
  assert.equal(readyForApproval(2, 3), false);
});

test("editorial graph: nothing skips a step", () => {
  assert.deepEqual(nextStates("idea"), ["borrador"]);
  assert.ok(!nextStates("borrador").includes("publicado"));
  assert.ok(nextStates("aprobado").includes("publicado"));
  assert.deepEqual(nextStates("nope"), []);
});

test("portfolio lines: red, amber, green, done", () => {
  const out = sortLines([{ light: "done" }, { light: "green" }, { light: "red" }, { light: "amber" }]);
  assert.deepEqual(out.map((l) => l.light), ["red", "amber", "green", "done"]);
});

test("calendar entries are grouped by date", () => {
  const g = groupByDate([{ date: "2026-12-20", key: "b" }, { date: "2026-12-14", key: "a" }, { date: "2026-12-20", key: "c" }]);
  assert.deepEqual(g.map((x) => [x.date, x.entries.length]), [["2026-12-14", 1], ["2026-12-20", 2]]);
});

test("a key result with an unreadable source shows no number", () => {
  assert.equal(krProgressLabel({ progress: 0.375, value_hidden: false }), "38 %");
  assert.equal(krProgressLabel({ progress: -1, value_hidden: true }), "—");
});
