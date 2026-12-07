// Unit tests of the company catalog helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { catalogEmpty, catalogErrKey, groupItems, proposableAgents, reasonKeys, statusTone, testRatio } from "./agentCatalogLogic.ts";

const item = (status, extra = {}) => ({ id: status, status, review_reasons: [], used_by: [], owners: [], ...extra });

test("the screen groups what can be used, what waits and what is closed", () => {
  const g = groupItems([item("published"), item("in_review"), item("pending"), item("rejected"), item("withdrawn")]);
  assert.deepEqual(g.published.map((i) => i.status), ["published", "in_review"]);
  assert.deepEqual(g.pending.map((i) => i.status), ["pending"]);
  assert.deepEqual(g.closed.map((i) => i.status), ["rejected", "withdrawn"]);
});

test("review reasons become sentences; unknown reasons never reach the screen", () => {
  assert.deepEqual(reasonKeys(["test_failed", "config_changed", "weird_code"]), ["catalog.reason.test_failed", "catalog.reason.config_changed"]);
  assert.deepEqual(reasonKeys(undefined), []);
});

test("errors are phrased by the backend's code, then by the status, never by their text", () => {
  assert.equal(catalogErrKey({ status: 409, code: "test_failed", message: "POST /x -> 409" }), "catalog.error.test_failed");
  assert.equal(catalogErrKey({ status: 403, code: "self_approval" }), "catalog.error.self_approval");
  assert.equal(catalogErrKey({ status: 409, code: "plan_limit" }), "catalog.error.plan_limit");
  assert.equal(catalogErrKey({ status: 403 }), "catalog.error.forbidden");
  assert.equal(catalogErrKey({ status: 404 }), "catalog.error.notfound");
  assert.equal(catalogErrKey({ status: 400 }), "catalog.error.invalid");
  assert.equal(catalogErrKey(new Error("boom")), "catalog.error.action");
  assert.equal(catalogErrKey({ status: 500, code: "internal" }), "catalog.error.action");
});

test("tones, ratio, proposable agents and the empty state", () => {
  assert.equal(statusTone("published"), "good");
  assert.equal(statusTone("in_review"), "mixed");
  assert.equal(statusTone("rejected"), "bad");
  assert.equal(statusTone("withdrawn"), "plain");
  assert.equal(testRatio({ test_passed: 3, test_total: 4 }), "3/4");
  assert.deepEqual(proposableAgents({ proposable: [{ agent_id: "a", listed: true }, { agent_id: "b", listed: false }] }).map((a) => a.agent_id), ["b"]);
  assert.equal(catalogEmpty({ items: [], proposable: [] }), true);
  assert.equal(catalogEmpty({ items: [item("pending")], proposable: [] }), false);
});
