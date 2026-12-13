import test from "node:test";
import assert from "node:assert/strict";
import { readClass, classTone, alwaysAsksAPerson, canBeAllowed, allowableCapabilities, effectiveAllowance } from "./riskLogic.ts";

test("an unknown class is read as WRITE, never as READ", () => {
  assert.equal(readClass("READ"), "READ");
  assert.equal(readClass("DESTRUCTIVE"), "DESTRUCTIVE");
  for (const x of [undefined, null, "", "read", "NOPE", 3]) assert.equal(readClass(x), "WRITE");
});

test("only a destructive action has no exception; only a write can be allowed", () => {
  assert.equal(alwaysAsksAPerson("DESTRUCTIVE"), true);
  assert.equal(alwaysAsksAPerson("WRITE"), false);
  assert.equal(canBeAllowed("WRITE"), true);
  for (const c of ["READ", "DRAFT", "DESTRUCTIVE"]) assert.equal(canBeAllowed(c), false);
  assert.match(classTone("DESTRUCTIVE"), /^#/);
});

test("the allowable capabilities are the WRITE ones the server marks", () => {
  const all = [
    { capability: "a/x", provider: "a", name: "x", class: "WRITE", label_key: "", can_allow: true },
    { capability: "a/y", provider: "a", name: "y", class: "DESTRUCTIVE", label_key: "", can_allow: false },
    { capability: "a/z", provider: "a", name: "z", class: "READ", label_key: "", can_allow: false },
  ];
  assert.deepEqual(allowableCapabilities(all).map((c) => c.capability), ["a/x"]);
});

test("an allowance goes down the tree and a refusal anywhere on the way wins", () => {
  const A = (dept_id, allow) => ({ dept_id, capability: "c", allow, reason: "r", set_by: "u", set_at: "" });
  const chain = ["ap", "fin"]; // ap is inside fin
  assert.equal(effectiveAllowance([], "c", chain), null);
  assert.deepEqual(effectiveAllowance([A("fin", true)], "c", chain), { allowed: true, source: "fin", reason: "r" });
  assert.equal(effectiveAllowance([A("fin", true), A("ap", false)], "c", chain).allowed, false);
  assert.equal(effectiveAllowance([A("", false), A("ap", true)], "c", chain).allowed, false);
  assert.equal(effectiveAllowance([A("", true)], "c", ["ventas"]).allowed, true);
  assert.equal(effectiveAllowance([A("fin", true)], "c", ["ventas"]), null);
});
