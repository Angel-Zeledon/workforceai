import test from "node:test";
import assert from "node:assert/strict";
import {
  EMPTY_WAVE_FORM, waveFormProblem, waveBody, formOfWave, activeCriteria, criteriaProgress, observeDaysLeft, checklistRows, readyCount,
  reasonProblem, canDecide, treeOrder, unassigned, canMoveDepartment, rolloutErrorKey, criterionUnit,
} from "./rolloutLogic.ts";

const wave = (o = {}) => ({ id: "w1", seq: 1, name: "Piloto", status: "planned", criteria: { observe_days: 14, min_adoption_pct: 0, max_rejection_pct: 0, max_incidents: null, max_cost_per_person: 0 }, departments: [], can_start: false, ...o });

test("form validation names what is wrong", () => {
  assert.equal(waveFormProblem(EMPTY_WAVE_FORM), "ro.err.name");
  const ok = { ...EMPTY_WAVE_FORM, name: "Oleada 1" };
  assert.equal(waveFormProblem(ok), "");
  assert.equal(waveFormProblem({ ...ok, observe_days: "400" }), "ro.err.days");
  assert.equal(waveFormProblem({ ...ok, min_adoption_pct: "101" }), "ro.err.pct");
  assert.equal(waveFormProblem({ ...ok, max_incidents: "-1" }), "ro.err.incidents");
  assert.equal(waveFormProblem({ ...ok, max_cost_per_person: "x" }), "ro.err.cost");
  assert.equal(waveFormProblem({ ...ok, planned_start: "12/01" }), "ro.err.date");
});

test("body: empty incidents means off (null), a zero means none allowed", () => {
  const b = waveBody({ ...EMPTY_WAVE_FORM, name: " A ", min_adoption_pct: "60,5" });
  assert.equal(b.name, "A");
  assert.equal(b.criteria.max_incidents, null);
  assert.equal(b.criteria.min_adoption_pct, 60.5);
  assert.equal(waveBody({ ...EMPTY_WAVE_FORM, name: "A", max_incidents: "0" }).criteria.max_incidents, 0);
});

test("form of a wave round-trips", () => {
  const w = wave({ criteria: { observe_days: 7, min_adoption_pct: 50, max_rejection_pct: 0, max_incidents: 2, max_cost_per_person: 0 } });
  const f = formOfWave(w);
  assert.equal(f.max_incidents, "2");
  assert.deepEqual(activeCriteria(w.criteria), ["adoption", "incidents"]);
  assert.equal(waveBody(f).criteria.min_adoption_pct, 50);
});

test("criteria progress", () => {
  assert.deepEqual(criteriaProgress(undefined), { met: 0, total: 0, pct: 0 });
  assert.deepEqual(criteriaProgress([{ met: true }, { met: false }, { met: true }, { met: true }]), { met: 3, total: 4, pct: 75 });
});

test("observation days left and when the decision opens", () => {
  const start = "2026-12-01T00:00:00Z";
  const w = wave({ status: "active", started_at: start });
  const day = 86400000;
  assert.equal(observeDaysLeft(w, Date.parse(start) + 4 * day), 10);
  assert.equal(canDecide(w, Date.parse(start) + 4 * day), false);
  assert.equal(observeDaysLeft(w, Date.parse(start) + 20 * day), 0);
  assert.equal(canDecide(w, Date.parse(start) + 20 * day), true);
  assert.equal(observeDaysLeft(wave(), 0), null);
  assert.equal(canDecide(wave({ status: "completed", started_at: start }), Date.parse(start) + 20 * day), false);
});

test("checklist is fixed in order and missing items are pending", () => {
  const rows = checklistRows({ dept_id: "d", name: "D", ready: false, checklist: [{ dept_id: "d", item: "training_done", done: true, by: "ana" }] });
  assert.deepEqual(rows.map((r) => r.item), ["leader_named", "rules_set", "training_done", "connectors_approved"]);
  assert.deepEqual(rows.map((r) => r.done), [false, false, true, false]);
  assert.equal(readyCount(wave({ departments: [{ ready: true }, { ready: false }] })).ready, 1);
});

test("the reason needs 10 characters", () => {
  assert.equal(reasonProblem("corto"), "ro.err.reason");
  assert.equal(reasonProblem("   corto   "), "ro.err.reason");
  assert.equal(reasonProblem("Cumple lo acordado"), "");
});

const offices = [
  { id: "gen", name: "General", general: true },
  { id: "fin", name: "Finanzas" },
  { id: "cxp", name: "Cuentas por pagar", parent_id: "fin" },
  { id: "ven", name: "Ventas" },
  { id: "prov", name: "Proveedores", parent_id: "cxp" },
];

test("tree order puts children under parents and leaves General out", () => {
  assert.deepEqual(treeOrder(offices).map((o) => [o.id, o.level]), [["fin", 0], ["cxp", 1], ["prov", 2], ["ven", 0]]);
});

test("unassigned departments and moving rules", () => {
  const w = wave({ departments: [{ dept_id: "fin" }] });
  assert.deepEqual(unassigned(offices, [w]).map((o) => o.id), ["cxp", "prov", "ven"]);
  assert.equal(canMoveDepartment(undefined), true);
  assert.equal(canMoveDepartment(w), true);
  assert.equal(canMoveDepartment(wave({ status: "active" })), false);
});

test("refusals read in plain words, never the server text", () => {
  assert.equal(rolloutErrorKey(403, "forbidden", "decide"), "ro.err.separation");
  assert.equal(rolloutErrorKey(409, "criteria_not_met", "decide"), "ro.err.criteria");
  assert.equal(rolloutErrorKey(409, "conflict", "start"), "ro.err.start");
  assert.equal(rolloutErrorKey(403, "forbidden", "readiness"), "ro.err.readiness403");
  assert.equal(rolloutErrorKey(403, "forbidden", "plan"), "ro.err.forbidden");
  assert.equal(rolloutErrorKey(500, undefined, "plan"), undefined);
  assert.equal(criterionUnit("cost"), "ro.val.cost");
});
