// Unit tests of the training center logic (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { flattenUnits, neighbors, routeProgress, moduleProgress, resumeUnit, mergeProgress, shuffleOrder, shownOptions, isRight, neededToPass, scorePractice,
  normalizeCode, isValidCode, remainingMs, clockOffset, fmtClock, mergeAnswers, examGate, answeredCount } from "./logic.ts";
import { FIXTURE_RUTA as R } from "./fixture.ts";

test("flattenUnits: reading order and global keys", () => {
  assert.deepEqual(flattenUnits(R).map((f) => f.key), ["empleado/primeros-pasos/abre-tu-chat", "empleado/primeros-pasos/pide-un-trabajo", "empleado/revisar/aprobar"]);
});

test("neighbors: unit n of m, arrows cross modules, practice after the last unit of a module", () => {
  const a = neighbors(R, "primeros-pasos", "abre-tu-chat");
  assert.equal(a.n, 1); assert.equal(a.m, 2); assert.equal(a.prev, null); assert.deepEqual(a.next, { modulo: "primeros-pasos", unidad: "pide-un-trabajo" }); assert.equal(a.lastOfModule, false);
  const b = neighbors(R, "primeros-pasos", "pide-un-trabajo");
  assert.equal(b.lastOfModule, true); assert.deepEqual(b.next, { modulo: "revisar", unidad: "aprobar" });
  const c = neighbors(R, "revisar", "aprobar");
  assert.equal(c.next, null); assert.equal(c.lastOfRoute, true); assert.deepEqual(c.prev, { modulo: "primeros-pasos", unidad: "pide-un-trabajo" });
  assert.equal(neighbors(R, "x", "y"), null);
});

test("progress per route and module, resume point", () => {
  const done = new Set(["empleado/primeros-pasos/abre-tu-chat"]);
  const p = routeProgress(R, done);
  assert.deepEqual([p.done, p.total, p.pct, p.minutesLeft, p.minutesTotal], [1, 3, 33, 15, 21]);
  assert.deepEqual(moduleProgress(R, "primeros-pasos", done), { done: 1, total: 2 });
  assert.equal(resumeUnit(R, done).unidad.id, "pide-un-trabajo");
  assert.equal(resumeUnit(R, new Set(flattenUnits(R).map((f) => f.key))), null);
  assert.equal(routeProgress({ ...R, modulos: [] }, done).pct, 0);
});

test("mergeProgress unions both sides", () => {
  assert.deepEqual([...mergeProgress(["a"], ["b", "a"])].sort(), ["a", "b"]);
});

test("shuffleOrder: a permutation, stable, differs by question", () => {
  const o = shuffleOrder("empleado/x", 0, 4);
  assert.deepEqual([...o].sort(), [0, 1, 2, 3]);
  assert.deepEqual(o, shuffleOrder("empleado/x", 0, 4));
  const firsts = new Set(Array.from({ length: 30 }, (_, i) => shuffleOrder("k", i, 4)[0]));
  assert.ok(firsts.size > 1, "the right answer is not always in the same place");
});

test("shownOptions and grading: the first option in the data is the right one", () => {
  const q = R.modulos[0].practica[0];
  const shown = shownOptions("k", 0, q);
  assert.equal(shown.length, 3);
  assert.equal(shown.filter((s) => isRight(s.orig)).length, 1);
  assert.equal(shown.find((s) => s.orig === 0).text, "Correcta");
  assert.equal(isRight(null), false);
});

test("scorePractice: 80 % passes", () => {
  assert.equal(neededToPass(5), 4); assert.equal(neededToPass(4), 4); assert.equal(neededToPass(30), 24);
  const s = scorePractice([0, 0, 1, 0, 0]);
  assert.deepEqual([s.right, s.total, s.passed, s.missed], [4, 5, true, [2]]);
  assert.equal(scorePractice([0, 1, 1, 0]).passed, false);
});

test("normalizeCode reads typed codes", () => {
  assert.equal(normalizeCode("wfa-ab12-cd34"), "WFA-AB12-CD34");
  assert.equal(normalizeCode(" wfa ab12 cd34 "), "WFA-AB12-CD34");
  assert.equal(normalizeCode("AB12CD34"), "WFA-AB12-CD34");
  assert.equal(normalizeCode("WFA-OB1L-CD34"), "WFA-0B11-CD34");
  assert.equal(normalizeCode("WFA-AB12"), ""); assert.equal(normalizeCode("WFA-UB12-CD34"), ""); assert.equal(isValidCode("hola"), false);
});

test("exam clock: server time, not the device's", () => {
  const off = clockOffset("Sat, 06 Dec 2026 10:00:00 GMT", Date.parse("2026-12-06T09:58:00Z"));
  assert.equal(off, 120_000);
  const now = Date.parse("2026-12-06T09:59:00Z");
  assert.equal(remainingMs("2026-12-06T10:30:00Z", now, off), 29 * 60_000);
  assert.equal(remainingMs("2026-12-06T09:00:00Z", now, off), 0);
  assert.equal(clockOffset(null, 5), 0);
  assert.equal(fmtClock(61_000), "01:01"); assert.equal(fmtClock(59 * 60_000 + 500), "59:01"); assert.equal(fmtClock(0), "00:00");
});

test("mergeAnswers: the server wins, the browser fills gaps, junk is dropped", () => {
  const qs = [{ q: "a", options: ["1", "2"] }, { q: "b", options: ["1", "2"] }, { q: "c", options: ["1", "2"] }];
  assert.deepEqual(mergeAnswers([1, null, null], [0, 1, 9], qs), [1, 1, null]);
  assert.deepEqual(mergeAnswers([], null, qs), [null, null, null]);
  assert.equal(answeredCount([1, null, 0]), 2);
});

test("examGate", () => {
  const now = Date.parse("2026-12-06T10:00:00Z");
  assert.equal(examGate(undefined, now).kind, "start");
  assert.equal(examGate({ cert: "e", status: "open" }, now).kind, "resume");
  assert.equal(examGate({ cert: "e", status: "passed" }, now).kind, "passed");
  assert.equal(examGate({ cert: "e", status: "failed", retry_at: "2026-12-07T10:00:00Z" }, now).kind, "wait");
  assert.equal(examGate({ cert: "e", status: "failed", retry_at: "2026-12-05T10:00:00Z" }, now).kind, "start");
});
