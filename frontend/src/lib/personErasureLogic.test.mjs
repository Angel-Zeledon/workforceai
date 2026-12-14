import test from "node:test";
import assert from "node:assert/strict";
import { confirmMatches, planLines, canErase, erasureErrorKey } from "./personErasureLogic.ts";

const person = { id: "u1", name: "Elena Ramírez Soto", email: "elena@acme.test", role: "member", member: true, other_orgs: false };
const plan = { person, chats: 2, messages: 30, notes: 0, deleted_rows: 40, deattributed_rows: 5, mention_rows: 1, audit_entries: 12, sessions: 1, agents_without_responsible: 0, keeps_account: false, held: false };

test("the confirmation is the name or the e-mail, in any case, never empty or partial", () => {
  assert.equal(confirmMatches("elena ramírez soto ", person), true);
  assert.equal(confirmMatches("ELENA@ACME.TEST", person), true);
  assert.equal(confirmMatches("Elena", person), false);
  assert.equal(confirmMatches("   ", person), false);
});

test("only the counters that are not zero are listed", () => {
  const keys = planLines(plan).map(([k]) => k);
  assert.ok(keys.includes("person.plan.chats") && keys.includes("person.plan.audit"));
  assert.ok(!keys.includes("person.plan.notes"));
});

test("a legal hold, an unconfirmed name or a request in flight stops the erase button", () => {
  assert.equal(canErase(plan, "Elena Ramírez Soto", false), true);
  assert.equal(canErase({ ...plan, held: true }, "Elena Ramírez Soto", false), false);
  assert.equal(canErase(plan, "otra", false), false);
  assert.equal(canErase(plan, "Elena Ramírez Soto", true), false);
  assert.equal(canErase(null, "x", false), false);
});

test("every server code maps to a sentence key, never to the code", () => {
  for (const c of ["person_legal_hold", "name_mismatch", "erase_self", "last_owner", "not_found", "unavailable", "protected", "whatever"]) {
    assert.match(erasureErrorKey(c), /^person\.err\./);
  }
  assert.equal(erasureErrorKey("person_legal_hold"), "person.err.hold");
});
