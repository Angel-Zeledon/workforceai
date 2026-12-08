import test from "node:test";
import assert from "node:assert/strict";
import { ALL_KIND, cycleDirection, fromHours, outcomesCsv, pctText, timeParts, toHours, visibleGroups } from "./outcomesLogic.ts";

const m = (o = {}) => ({ cases: 10, done: 9, unattended: 8, exceptions: 1, reworked: 1, few: false, cycle_median_hours: 5.5, cycle_p90_hours: 9, unattended_pct: 80, exception_pct: 10, rework_pct: 10, on_time_cases: 0, on_time_pct: null, ...o });
const g = (id, name, mo, baseline = null) => ({ id, name, measures: m(mo), trend: null, baseline });

test("time is shown as minutes, hours or days", () => {
  assert.deepEqual(timeParts(0.25), { unit: "min", n: 15 });
  assert.deepEqual(timeParts(0.001), { unit: "min", n: 1 });
  assert.deepEqual(timeParts(5.55), { unit: "hours", n: 5.6 });
  assert.deepEqual(timeParts(72), { unit: "days", n: 3 });
  assert.equal(timeParts(null).unit, "none");
  assert.equal(timeParts(-1).unit, "none");
});

test("the baseline the leader types becomes hours and back", () => {
  assert.equal(toHours("3", "days"), 72);
  assert.equal(toHours("1,5", "hours"), 1.5);
  assert.equal(toHours("0", "hours"), null);
  assert.equal(toHours("abc", "days"), null);
  assert.equal(toHours("400", "days"), null);
  assert.deepEqual(fromHours(72), { value: "3", unit: "days" });
  assert.deepEqual(fromHours(36), { value: "36", unit: "hours" });
});

test("direction of the change of the cycle time", () => {
  assert.equal(cycleDirection(-20), "faster");
  assert.equal(cycleDirection(15), "slower");
  assert.equal(cycleDirection(0.4), "same");
  assert.equal(cycleDirection(null), "none");
});

test("a rate with too few cases is a dash, never a number", () => {
  assert.equal(pctText(null), "—");
  assert.equal(pctText(83.3), "83,3 %");
});

test("groups show when they have work or a baseline", () => {
  const baseline = { baseline_hours: 72, target_hours: null, note: "", change_pct: null };
  const out = visibleGroups([g("a", "A", { cases: 0 }), g("b", "B", { cases: 0 }, baseline), g("c", "C")]);
  assert.deepEqual(out.map((x) => x.id), ["b", "c"]);
});

const labels = { scope: "Nivel", department: "Departamento", name: "Nombre", cases: "Casos", median: "Mediana", p90: "P90", unattended: "Sin intervención", exceptions: "Excepciones",
  rework: "Retrabajo", onTime: "Plazo", baseline: "Antes", change: "Cambio", scopeDept: "Departamento", scopeAgent: "Agente", scopeKind: "Tipo", general: "General", all: "Todo" };

test("the CSV has departments, agents and kinds, no people, and empty cells for few cases", () => {
  const few = m({ cases: 2, few: true, cycle_median_hours: null, cycle_p90_hours: null, unattended_pct: null, exception_pct: null, rework_pct: null });
  const dept = { ...g("general", "General", {}), counts_only: false, agents: [g("a1", "=Agente", {})], kinds: [g(ALL_KIND, "", { ...few }), g("factura", "Facturas", {}, { baseline_hours: 72, target_hours: null, note: "", change_pct: -90.3 })] };
  const csv = outcomesCsv([dept], labels, (d) => d.id === "general");
  const lines = csv.trim().split("\r\n");
  assert.equal(lines.length, 5);
  assert.equal(lines[1], "Departamento,General,General,10,5.5,9,80,10,10,,,");
  assert.ok(lines[2].includes("'=Agente"), "a name that starts like a formula is neutralised");
  assert.equal(lines[3], "Tipo,General,Todo,2,,,,,,,,");
  assert.equal(lines[4], "Tipo,General,Facturas,10,5.5,9,80,10,10,,72,-90.3");
  assert.ok(!/persona|user/i.test(lines[0]), "no column for people");
});
