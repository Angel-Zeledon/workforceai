import test from "node:test";
import assert from "node:assert/strict";
import { holdProblem, searchProblem, totalRows, cell, canExport } from "./legalLogic.ts";

test("a hold needs a target (unless it is the whole company), a reason and a date that is not in the future", () => {
  assert.equal(holdProblem({ scope: "org", target: "", reason: "Litigio", date: "" }, "2026-12-07"), "");
  assert.equal(holdProblem({ scope: "person", target: "", reason: "Litigio", date: "" }, "2026-12-07"), "legal.err.person");
  assert.equal(holdProblem({ scope: "department", target: " ", reason: "Litigio", date: "" }, "2026-12-07"), "legal.err.department");
  assert.equal(holdProblem({ scope: "org", target: "", reason: " a ", date: "" }, "2026-12-07"), "legal.err.reason");
  assert.equal(holdProblem({ scope: "org", target: "", reason: "Litigio", date: "2026-12-08" }, "2026-12-07"), "legal.err.future");
});

test("a search needs a criterion and coherent dates", () => {
  const base = { person: "", department: "", from: "", to: "", text: "", kinds: [] };
  assert.equal(searchProblem(base), "legal.err.noFilter");
  assert.equal(searchProblem({ ...base, text: "  " }), "legal.err.noFilter");
  assert.equal(searchProblem({ ...base, person: "u1" }), "");
  assert.equal(searchProblem({ ...base, from: "2026-02-01", to: "2026-01-01" }), "legal.err.dates");
});

test("helpers", () => {
  assert.equal(totalRows({ a: 2, b: 3 }), 5);
  assert.equal(cell("a\n  b"), "a b");
  assert.equal(cell("x".repeat(200)).length, 140);
  assert.equal(canExport("owner", null), true);
  assert.equal(canExport("admin", null), false);
  assert.equal(canExport("admin", { can_export: true }), true);
});
