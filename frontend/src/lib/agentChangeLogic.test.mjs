// Unit tests of "Pedir un cambio a mi agente" (run: node --test src/lib/agentChangeLogic.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { CHANGE_MAX, NOTE_MAX, answerIssue, changeIssue, forAgent, statusKey, unseenOf } from "./agentChangeLogic.ts";

test("changeIssue: empty and too long are refused, the limit is the server's", () => {
  assert.equal(changeIssue("  "), "empty");
  assert.equal(changeIssue("que responda más corto"), null);
  assert.equal(changeIssue("é".repeat(CHANGE_MAX)), null);
  assert.equal(changeIssue("é".repeat(CHANGE_MAX + 1)), "long");
});

test("answerIssue: declining needs the reason, done may go without a note", () => {
  assert.equal(answerIssue(false, "  "), "reason");
  assert.equal(answerIssue(false, "Es solo de socios."), null);
  assert.equal(answerIssue(true, ""), null);
  assert.equal(answerIssue(true, "a".repeat(NOTE_MAX + 1)), "long");
});

test("statusKey and unseenOf: the dot counts answers not yet read, never the waiting ones", () => {
  assert.equal(statusKey("done"), "empchg.status.done");
  assert.equal(statusKey("declined"), "empchg.status.declined");
  assert.equal(statusKey("pending"), "empchg.status.pending");
  assert.equal(statusKey("whatever"), "empchg.status.pending");
  assert.equal(unseenOf([{ status: "pending", seen: false }, { status: "done", seen: false }, { status: "declined", seen: true }, { status: "declined", seen: false }]), 2);
});

test("forAgent puts the agent on screen first and keeps the order inside each group", () => {
  const r = (id, agent_id) => ({ id, agent_id });
  assert.deepEqual(forAgent([r("1", "b"), r("2", "a"), r("3", "b"), r("4", "a")], "a").map((x) => x.id), ["2", "4", "1", "3"]);
});
