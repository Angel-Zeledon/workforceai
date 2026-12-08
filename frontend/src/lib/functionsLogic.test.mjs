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
