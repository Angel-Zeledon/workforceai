import test from "node:test";
import assert from "node:assert/strict";
import { rollbackTargets, canRollback, errorKey, stage, actions, lastRunBySet, overrideValid, setProblem, splitLines, chainOf, requirementsFor, emptyCase } from "./almLogic.ts";

const env = (o = {}) => ({ draft: { config_hash: "b" }, test: null, production: null, pending: null, can_request: true, can_decide: true, can_override: false, ...o });

test("errors never expose codes and always map to a sentence key", () => {
  assert.equal(errorKey("gate_failed"), "alm.err.gate");
  assert.equal(errorKey("stale_version"), "alm.err.stale");
  assert.equal(errorKey("own_change"), "alm.err.ownChange");
  assert.equal(errorKey("???", 403), "alm.err.forbidden");
  assert.equal(errorKey(undefined, 500), "alm.err.generic");
});

test("stage follows the fingerprint, not the version number", () => {
  assert.equal(stage(env()), "draft");
  assert.equal(stage(env({ test: { config_hash: "b" } })), "test");
  assert.equal(stage(env({ test: { config_hash: "a" } })), "draft");
  assert.equal(stage(env({ test: { config_hash: "b" }, production: { config_hash: "b" } })), "production");
});

test("the requester cannot approve; a pending request blocks new ones", () => {
  const p = { requested_by: "ana", gate: { passed: false, items: [] } };
  const a = actions(env({ test: { config_hash: "b" }, pending: p, can_override: true }), "ana");
  assert.equal(a.approve, false); assert.equal(a.cancel, true); assert.equal(a.toProduction, false);
  const b = actions(env({ pending: p, can_override: true }), "beto");
  assert.equal(b.approve, true); assert.equal(b.override, true); assert.equal(b.cancel, false);
  assert.equal(actions(env({ test: { config_hash: "b" } }), "ana").toProduction, true);
  assert.equal(actions(env({ can_request: false }), "x").toTest, false);
});

test("last run per set takes the newest and override needs a real reason", () => {
  const m = lastRunBySet([{ set_id: "s", id: "2" }, { set_id: "s", id: "1" }]);
  assert.equal(m.s.id, "2");
  assert.equal(overrideValid("corto"), false);
  assert.equal(overrideValid("es urgente por el cliente"), true);
});

test("a set needs a name, cases, a question and a way to grade", () => {
  const ok = { ...emptyCase(), prompt: "¿Plazo?", facts: ["30 días"] };
  assert.equal(setProblem("", [ok]), "name");
  assert.equal(setProblem("Plazos", []), "cases");
  assert.equal(setProblem("Plazos", [{ ...ok, prompt: " " }]), "prompt");
  assert.equal(setProblem("Plazos", [{ ...ok, facts: [] }]), "criteria");
  assert.equal(setProblem("Plazos", [{ ...ok, facts: [], must_cite: true }]), "");
  assert.equal(setProblem("Plazos", [ok]), "");
  assert.deepEqual(splitLines(" a \n\n b "), ["a", "b"]);
});

const tree = [{ id: "fin", name: "Finanzas" }, { id: "ap", name: "Cuentas por pagar", parent_id: "fin" }, { id: "prov", name: "Proveedores nacionales", parent_id: "ap" }, { id: "rh", name: "RR. HH." }];

test("requirements come down the tree and the strictest wins", () => {
  assert.deepEqual(chainOf("prov", tree), ["prov", "ap", "fin", "general"]);
  const reqs = [
    { id: "1", office_id: "general", set_id: "s1", min_score: 60 },
    { id: "2", office_id: "fin", set_id: "s1", min_score: 80 },
    { id: "3", office_id: "ap", set_id: "s2", min_score: 50 },
    { id: "4", office_id: "rh", set_id: "s3", min_score: 90 },
  ];
  const rows = requirementsFor("prov", tree, reqs);
  assert.equal(rows.length, 2);
  const s1 = rows.find((r) => r.req.set_id === "s1");
  assert.equal(s1.req.min_score, 80); assert.equal(s1.inherited, true); assert.equal(s1.fromName, "Finanzas");
  assert.equal(rows.some((r) => r.req.set_id === "s3"), false); // another branch never applies
  assert.equal(requirementsFor("ap", tree, reqs).find((r) => r.req.set_id === "s2").inherited, false);
});

test("the sole approver sees the exception only with a pending request", () => {
  const p = { requested_by: "ana", gate: { passed: true, items: [] } };
  assert.equal(actions(env({ pending: p, sole_approver: true }), "ana").sole, true);
  assert.equal(actions(env({ sole_approver: true }), "ana").sole, false);
  assert.equal(actions(env({ pending: p }), "ana").sole, false);
  assert.equal(errorKey("sole_reason_required"), "alm.err.soleReason");
});

test("rollback offers only versions older than production, newest first, and waits for permission and pending requests", () => {
  assert.deepEqual(rollbackTargets({ production: { version: 5 }, rollback_targets: [2, 4, 3, 7, 4] }), [4, 3, 2]);
  assert.deepEqual(rollbackTargets({ production: null, rollback_targets: [1, 2] }), []);
  assert.deepEqual(rollbackTargets({ production: { version: 2 } }), []);
  assert.equal(canRollback({ can_request: true, pending: null }), true);
  assert.equal(canRollback({ can_request: false, pending: null }), false);
  assert.equal(canRollback({ can_request: true, pending: { id: "p" } }), false);
  assert.equal(errorKey("not_a_rollback_target"), "alm.err.stale");
});
