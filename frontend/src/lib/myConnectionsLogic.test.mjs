import test from "node:test";
import assert from "node:assert/strict";
import { credModeOf, returnState } from "./myConnectionsLogic.ts";

test("a connection is on the company account unless it says otherwise", () => {
  assert.equal(credModeOf({}), "company");
  assert.equal(credModeOf({ source: { oauth: {} } }), "company");
  assert.equal(credModeOf({ source: { oauth: { cred_mode: "person" } } }), "person");
  assert.equal(credModeOf({ source: { oauth: { cred_mode: "person_required" } } }), "person_required");
  assert.equal(credModeOf({ source: { oauth: { cred_mode: "whatever" } } }), "company");
});

test("the way back from the consent screen is read without showing anything technical", () => {
  assert.equal(returnState(""), undefined);
  assert.equal(returnState("?connected=1"), undefined); // the company login lands here too: only the personal one counts
  assert.equal(returnState("?personal=1&connected=cn_1"), "connected");
  assert.equal(returnState("?personal=1&error=consent_denied"), "denied");
  assert.equal(returnState("?personal=1&error=scope_overreach"), "failed");
});
