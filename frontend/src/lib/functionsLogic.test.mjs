// Unit tests of the functions of direction helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { toggleFunction, readFunctions, adminLanding } from "./functionsLogic.ts";

test("toggleFunction keeps the order and removes", () => {
  assert.deepEqual(toggleFunction(["finance"], "business"), ["business", "finance"]);
  assert.deepEqual(toggleFunction(["business", "finance"], "business"), ["finance"]);
  assert.deepEqual(toggleFunction([], "magic"), []);
});
test("readFunctions ignores unknown values", () => {
  assert.deepEqual(readFunctions(["platform", "x", "business"]), ["business", "platform"]);
  assert.deepEqual(readFunctions(null), []);
});
test("adminLanding", () => {
  assert.equal(adminLanding("administration"), "administration");
  assert.equal(adminLanding("direction"), "direction");
  assert.equal(adminLanding("person"), "other");
});

import { showArea } from "./functionsLogic.ts";
const AREAS = ["direction", "billing", "audit", "legal", "platform"];
test("showArea: an administrator with only the platform sees no business, billing or compliance entries", () => {
  assert.deepEqual(AREAS.map((a) => showArea(["platform"], a)), [false, false, false, false, true]);
});
test("showArea: finance opens billing; compliance opens audit and legal; business opens direction, billing, audit and legal", () => {
  assert.deepEqual(AREAS.map((a) => showArea(["finance"], a)), [false, true, false, false, false]);
  assert.deepEqual(AREAS.map((a) => showArea(["compliance"], a)), [false, false, true, true, false]);
  assert.deepEqual(AREAS.map((a) => showArea(["business"], a)), [true, true, true, true, false]);
});
test("showArea: unknown functions (not loaded yet, open demo) show everything; none hides everything", () => {
  assert.equal(showArea(null, "direction"), true);
  assert.equal(showArea([], "platform"), false);
});

test("showArea: the financial controls open to finance, compliance and business, not to platform alone", () => {
  assert.equal(showArea(["finance"], "controls"), true);
  assert.equal(showArea(["compliance"], "controls"), true);
  assert.equal(showArea(["business"], "controls"), true);
  assert.equal(showArea(["platform"], "controls"), false);
});
