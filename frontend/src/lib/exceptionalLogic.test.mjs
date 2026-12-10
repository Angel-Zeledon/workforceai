// Unit tests of the exceptional access helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { parseHours, canSendRequest, isOpen, stateKey, deciderKey, approvalsNeeded, canSendKind } from "./exceptionalLogic.ts";

test("parseHours accepts whole hours up to a week", () => {
  assert.equal(parseHours("72"), 72);
  assert.equal(parseHours("0"), null);
  assert.equal(parseHours("169"), null);
  assert.equal(parseHours("2.5"), null);
  assert.equal(parseHours("abc"), null);
});
test("canSendRequest needs a department, a real reason and a valid duration", () => {
  assert.equal(canSendRequest("soporte", "investigación interna caso 12", "72"), true);
  assert.equal(canSendRequest("", "investigación interna caso 12", "72"), false);
  assert.equal(canSendRequest("soporte", "corto", "72"), false);
  assert.equal(canSendRequest("soporte", "investigación interna caso 12", "0"), false);
});
test("isOpen and stateKey", () => {
  assert.equal(isOpen({ state: "active" }), true);
  assert.equal(isOpen({ state: "denied" }), false);
  assert.equal(stateKey("revoked"), "func.xa.state.revoked");
  assert.equal(stateKey("weird"), "func.xa.state.expired");
});
test("who decides and how many approvals a case needs", () => {
  assert.equal(deciderKey({ kind: "standard" }), "func.xa.decider.leader");
  assert.equal(deciderKey({}), "func.xa.decider.leader");
  assert.equal(deciderKey({ kind: "investigation" }), "func.xa.decider.compliance");
  assert.equal(approvalsNeeded({ kind: "investigation" }), 2);
  assert.equal(approvalsNeeded({ kind: "standard" }), 1);
});
test("a confidential request is an investigation with a legal basis", () => {
  assert.equal(canSendKind("standard", false, ""), true);
  assert.equal(canSendKind("investigation", false, ""), true);
  assert.equal(canSendKind("standard", true, "requerimiento judicial 55"), false);
  assert.equal(canSendKind("investigation", true, "corto"), false);
  assert.equal(canSendKind("investigation", true, "requerimiento judicial 55"), true);
  assert.equal(canSendKind("weird", false, ""), false);
});
