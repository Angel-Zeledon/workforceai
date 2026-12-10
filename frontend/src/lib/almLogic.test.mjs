import test from "node:test";
import assert from "node:assert/strict";
import { errorKey, stage, actions, lastRunBySet, overrideValid } from "./almLogic.ts";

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
