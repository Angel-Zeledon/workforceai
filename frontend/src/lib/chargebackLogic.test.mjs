// Unit tests of the «Imputación» screen logic (run: node --test src/lib/chargebackLogic.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { codeError, errorKey, kindKey, linesOf, periodEnded, periodLabel, periodOptions, reasonOk, treeRows } from "./chargebackLogic.ts";

test("period options go back month by month across the year", () => {
  const o = periodOptions(new Date(Date.UTC(2026, 1, 10)), 4);
  assert.deepEqual(o, ["2026-02", "2026-01", "2025-12", "2025-11"]);
});

test("a month can be closed only after it ended", () => {
  const now = new Date(Date.UTC(2026, 11, 8));
  assert.equal(periodEnded("2026-11", now), true);
  assert.equal(periodEnded("2026-12", now), false);
  assert.equal(periodEnded("nope", now), false);
});

test("the period reads as a month and a year", () => {
  assert.match(periodLabel("2026-11", "es"), /noviembre/i);
  assert.match(periodLabel("2026-11", "en"), /November/);
  assert.equal(periodLabel("x", "es"), "x");
});

test("the cost centre code follows the server's rule", () => {
  assert.equal(codeError("CC-100", "6100"), "");
  assert.equal(codeError("", "whatever"), ""); // empty removes the centre
  assert.equal(codeError("mal codigo!", ""), "code");
  assert.equal(codeError("-x", ""), "code");
  assert.equal(codeError("CC-1", "no valid"), "gl");
  assert.equal(codeError("A".repeat(33), ""), "code");
});

test("re-opening needs a real reason", () => {
  assert.equal(reasonOk("   "), false);
  assert.equal(reasonOk("ok"), false);
  assert.equal(reasonOk("faltaba una factura"), true);
});

test("departments show as a tree, a parent before its children", () => {
  const rows = treeRows([
    { id: "c", parent_id: "b" }, { id: "general" }, { id: "a" }, { id: "b", parent_id: "a" }, { id: "x", parent_id: "gone" },
  ]);
  assert.deepEqual(rows.map((r) => [r.id, r.depth]), [["general", 0], ["a", 0], ["b", 1], ["c", 2], ["x", 0]]);
});

test("a cycle in the parents never loops", () => {
  const rows = treeRows([{ id: "a", parent_id: "b" }, { id: "b", parent_id: "a" }]);
  assert.equal(rows.length, 0); // nobody is a root: nothing to draw, and nothing hangs
});

test("lines of a department, the biggest first; unknown kinds read as agents", () => {
  const l = linesOf([
    { department_id: "a", department_name: "A", kind: "agents", amount: 5 },
    { department_id: "b", department_name: "B", kind: "agents", amount: 99 },
    { department_id: "a", department_name: "A", kind: "shared", amount: 20 },
  ], "a");
  assert.deepEqual(l.map((x) => x.amount), [20, 5]);
  assert.equal(kindKey("shared_out"), "chargeback.kind.shared_out");
  assert.equal(kindKey("???"), "chargeback.kind.agents");
});

test("only the codes the screen explains get their own sentence", () => {
  assert.equal(errorKey("not_latest"), "chargeback.err.not_latest");
  assert.equal(errorKey("forbidden"), undefined);
  assert.equal(errorKey(undefined), undefined);
});
