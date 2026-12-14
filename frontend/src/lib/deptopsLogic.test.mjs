// Unit tests of the Finanzas, Compras, RR. HH. and Legal helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { bandTone, errCodeKey, fromCents, nextTaskStates, nomCountsOk, noticeTone, repseTone, sortReasons, taskTone, toCents, usageTone, weightsOk } from "./deptopsLogic.ts";
import { deptKind } from "./bizworkLogic.ts";

test("amounts travel in cents and never drift", () => {
  assert.equal(toCents(1234.56), 123456);
  assert.equal(fromCents(123456), 1234.56);
  assert.equal(toCents(0.1 + 0.2), 30);
});

test("a refusal code has a sentence only when the screen knows it", () => {
  const has = (k) => k === "dops.err.band_range";
  assert.equal(errCodeKey("band_range", has), "dops.err.band_range");
  assert.equal(errCodeKey("surprise", has), "");
  assert.equal(errCodeKey(undefined, has), "");
});

test("a task that needs review cannot be marked done by its preparer", () => {
  assert.ok(nextTaskStates("in_progress", false).includes("done"));
  assert.ok(!nextTaskStates("in_progress", true).includes("done"));
  assert.deepEqual(nextTaskStates("done", false), []);
  assert.equal(taskTone("pending", true), "bad");
  assert.equal(taskTone("done", true), "ok");
});

test("blocking reasons of an order come first", () => {
  const l = sortReasons([{ severity: "warn", code: "a" }, { severity: "block", code: "b" }]);
  assert.equal(l[0].code, "b");
});

test("the usage of a framework turns amber at 80 and red at 100", () => {
  assert.equal(usageTone(79), "ok");
  assert.equal(usageTone(80), "warn");
  assert.equal(usageTone(100), "bad");
});

test("weights must add up to 100", () => {
  assert.ok(weightsOk([50, 20, 20, 10]));
  assert.ok(!weightsOk([50, 20, 20, 5]));
});

test("NOM-035 counts must add up to the people who answered", () => {
  assert.ok(nomCountsOk(10, { nulo: 6, bajo: 4 }));
  assert.ok(!nomCountsOk(10, { nulo: 6, bajo: 3 }));
});

test("tones of bands, notices and REPSE", () => {
  assert.equal(bandTone("within"), "ok");
  assert.equal(bandTone("above"), "warn");
  assert.equal(noticeTone("missed", -2), "bad");
  assert.equal(noticeTone("ready", 2), "warn");
  assert.equal(noticeTone("filed"), "ok");
  assert.equal(repseTone("unverified"), "warn");
  assert.equal(repseTone("expired"), "bad");
});

test("which specialised department an office is", () => {
  assert.equal(deptKind("Finanzas", false), "finance");
  assert.equal(deptKind("Contabilidad", false), "finance");
  assert.equal(deptKind("Compras", false), "procurement");
  assert.equal(deptKind("RR. HH.", false), "hr");
  assert.equal(deptKind("Recursos Humanos", false), "hr");
  assert.equal(deptKind("Legal", false), "legal");
  assert.equal(deptKind("Ventas", false), null);
  assert.equal(deptKind("General", true), null);
});
