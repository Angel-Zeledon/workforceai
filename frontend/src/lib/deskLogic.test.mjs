import test from "node:test";
import assert from "node:assert/strict";
import { statusKey, reasonKey, newestFirst, waitingCount, unseenAnswers, filterQuestions, canAsk, canAnswer, togglePath, baseName, answeringAgents, MAX_QUESTION } from "./deskLogic.ts";

test("status and reason keys fall back to the usual wording", () => {
  assert.equal(statusKey("escalated"), "desk.status.escalated");
  assert.equal(statusKey("answered_person"), "desk.status.answered_person");
  assert.equal(statusKey("whatever"), "desk.status.answered_agent");
  assert.equal(reasonKey("sensitive"), "desk.reason.sensitive");
  assert.equal(reasonKey("a_code_nobody_knows"), "desk.reason.not_in_docs");
  assert.equal(reasonKey(undefined), "desk.reason.not_in_docs");
});

test("my questions: newest first, how many wait, which answers I have not seen", () => {
  const mine = [
    { id: "a", created_at: "2026-12-01T10:00:00Z", status: "answered_agent" },
    { id: "b", created_at: "2026-12-03T10:00:00Z", status: "escalated" },
    { id: "c", created_at: "2026-12-02T10:00:00Z", status: "answered_person" },
  ];
  assert.deepEqual(newestFirst(mine).map((q) => q.id), ["b", "c", "a"]);
  assert.equal(waitingCount(mine), 1);
  assert.deepEqual(unseenAnswers(mine, new Set()), ["c"]);
  assert.deepEqual(unseenAnswers(mine, new Set(["c"])), []);
});

test("the department filters its questions by status", () => {
  const qs = [{ status: "escalated" }, { status: "answered_agent" }, { status: "answered_agent" }, { status: "answered_person" }];
  assert.equal(filterQuestions(qs, "all").length, 4);
  assert.equal(filterQuestions(qs, "answered_agent").length, 2);
  assert.equal(filterQuestions(qs, "escalated").length, 1);
});

test("a question needs a department and some text within the limit", () => {
  assert.equal(canAsk("", "hola"), false);
  assert.equal(canAsk("hr", "   "), false);
  assert.equal(canAsk("hr", "¿Cuántos días?"), true);
  assert.equal(canAsk("hr", "x".repeat(MAX_QUESTION)), true);
  assert.equal(canAsk("hr", "x".repeat(MAX_QUESTION + 1)), false);
  assert.equal(canAnswer(""), false);
  assert.equal(canAnswer("Sí."), true);
});

test("publishing a path adds it once and taking it back removes it", () => {
  let p = togglePath([], "/Offices/RRHH/Guia.pdf", true);
  p = togglePath(p, "/Offices/RRHH/Guia.pdf", true);
  p = togglePath(p, "/Offices/RRHH/Beneficios.pdf", true);
  assert.deepEqual(p, ["/Offices/RRHH/Guia.pdf", "/Offices/RRHH/Beneficios.pdf"]);
  assert.deepEqual(togglePath(p, "/Offices/RRHH/Guia.pdf", false), ["/Offices/RRHH/Beneficios.pdf"]);
  assert.equal(baseName("/Offices/RRHH/Guia.pdf"), "Guia.pdf");
});

test("only agents of the department are offered to answer", () => {
  const agents = [{ id: "a", name: "Zoe", office_id: "hr" }, { id: "b", name: "Ana", office_id: "hr" }, { id: "c", name: "Max", office_id: "legal" }];
  assert.deepEqual(answeringAgents(agents, "hr").map((a) => a.id), ["b", "a"]);
});
