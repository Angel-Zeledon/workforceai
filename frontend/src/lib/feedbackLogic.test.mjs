// Unit tests of the thumb-of-usefulness helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { canRate, cleanComment, clickAction, errKey, pctText, pctTone, reasonKey } from "./feedbackLogic.ts";

test("the same thumb takes the vote back, the other one changes it", () => {
  assert.equal(clickAction(undefined, "up"), "set");
  assert.equal(clickAction("up", "up"), "remove");
  assert.equal(clickAction("up", "down"), "set");
});

test("comments are one short line", () => {
  assert.equal(cleanComment("  a\n b  "), "a b");
  assert.equal(Array.from(cleanComment("x".repeat(500))).length, 300);
});

test("percentage and tone", () => {
  assert.equal(pctText({ votes: 0, up: 0, down: 0, useful_pct: null, reasons: [] }), "");
  assert.equal(pctText({ votes: 2, up: 1, down: 1, useful_pct: 50, reasons: [] }), "50 %");
  assert.equal(pctTone(null), "none");
  assert.equal(pctTone(85), "good");
  assert.equal(pctTone(70), "mixed");
  assert.equal(pctTone(10), "bad");
});

test("reasons and errors never show a technical word", () => {
  assert.equal(reasonKey("incomplete"), "fb.reason.incomplete");
  assert.equal(reasonKey("whatever"), "fb.reason.other");
  assert.equal(errKey({ status: 403 }), "fb.error.forbidden");
  assert.equal(errKey({ status: 500 }), "fb.error.action");
});

test("only the answers of an agent can be rated", () => {
  const base = { id: "m1", from: "legal", kind: "chat", conversation: "agent:legal" };
  assert.equal(canRate(base), true);
  assert.equal(canRate({ ...base, conversation: "office", kind: "answer" }), true);
  assert.equal(canRate({ ...base, from: "user" }), false);
  assert.equal(canRate({ ...base, id: "local:1" }), false);
  assert.equal(canRate({ ...base, kind: "delegation" }), false);
  assert.equal(canRate({ ...base, conversation: "req-1" }), false);
});
