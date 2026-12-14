// Unit tests of the Marketing and Dirección helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  categoryKey, confidenceKey, editorialKey, escalationKey, groupByDate, krProgressLabel, lineTotal, monthGrid, monthRange, nextStates, parseAmount, ragKey, readyForApproval, sheetIssues, sortFindings, sortLines, splitLines, verdictKey, weekOf, workSections,
} from "./bizworkLogic.ts";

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

test("each kind of department gets its own tools", () => {
  assert.deepEqual(workSections("Marketing", false).slice(0, 2), ["editorial", "claims"]);
  assert.ok(workSections("Comunicación Corporativa", false).includes("voice"));
  assert.ok(workSections("Dirección de Proyectos", false).includes("portfolio"));
  assert.ok(workSections("General", true).includes("board"));
  assert.deepEqual(workSections("Finanzas", false), ["close", "fpa", "agreements", "okr", "budget"]);
  assert.ok(workSections("Compras", false).includes("contracts"));
  assert.ok(workSections("RR. HH.", false).includes("bands"));
  assert.ok(workSections("RR. HH.", false).includes("hraccess"));
  assert.ok(workSections("Legal", false).includes("pld"));
  assert.deepEqual(workSections("Ventas", false), ["agreements", "okr", "budget"]);
  assert.ok(!workSections("Finanzas", false).includes("claims"));
});

test("month grid starts on Monday and covers the whole month", () => {
  const g = monthGrid(2026, 11); // December 2026 starts on a Tuesday
  assert.equal(g[0][0], null);
  assert.equal(g[0][1], "2026-12-01");
  assert.equal(g.flat().filter(Boolean).length, 31);
  assert.ok(g.every((w) => w.length === 7));
  assert.deepEqual(monthRange(2026, 1), ["2026-02-01", "2026-02-28"]);
  assert.equal(weekOf("2026-12-16")[0], "2026-12-14");
  assert.equal(weekOf("2026-12-16")[6], "2026-12-20");
});

test("amounts typed by people", () => {
  assert.equal(parseAmount("1,250.50"), 1250.5);
  assert.equal(parseAmount("1.250,50"), 1250.5);
  assert.equal(parseAmount("$300"), 300);
  assert.equal(parseAmount("1,500"), 1500);
  assert.equal(parseAmount(""), null);
  assert.equal(parseAmount("abc"), null);
});

test("the sheet is checked before it is sent", () => {
  assert.deepEqual(sheetIssues([]), [{ line: 0, kind: "no_lines" }]);
  assert.equal(lineTotal([1, null, 2]), 3);
  assert.deepEqual(sheetIssues([{ months: [1, 2], total: 3 }, { months: [1, 2], total: 4 }, { months: [-1], total: null }]), [{ line: 2, kind: "line_total" }, { line: 3, kind: "negative" }]);
  assert.deepEqual(splitLines(" a \n\n b"), ["a", "b"]);
});
