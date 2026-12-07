// Unit tests of "Lo que recuerda tu agente" (run: node --test src/lib/personMemoryLogic.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { MEMORY_MAX, memoryIssue, savedBy, sharedTitle, stripLeadIn } from "./personMemoryLogic.ts";

test("memoryIssue: empty and too long are refused, the limit is the server's", () => {
  assert.equal(memoryIssue("   "), "empty");
  assert.equal(memoryIssue("Prefiero respuestas cortas"), null);
  assert.equal(memoryIssue("a".repeat(MEMORY_MAX)), null);
  assert.equal(memoryIssue("a".repeat(MEMORY_MAX + 1)), "long");
});

test("stripLeadIn drops «Recuerda que» in the three languages and keeps the rest", () => {
  assert.equal(stripLeadIn("Recuerda que prefiero respuestas cortas"), "prefiero respuestas cortas");
  assert.equal(stripLeadIn("  remember that I sign as Lic. Rivas "), "I sign as Lic. Rivas");
  assert.equal(stripLeadIn("Lembre-se de que prefiro resumos"), "prefiro resumos");
  assert.equal(stripLeadIn("Mi jefa se llama Marta"), "Mi jefa se llama Marta");
  assert.equal(memoryIssue(stripLeadIn("Recuerda que")), "empty");
});

test("savedBy names the agent, and is null when the person wrote it", () => {
  assert.equal(savedBy({ agent_id: "a1", agent_name: "Sofía" }), "Sofía");
  assert.equal(savedBy({ agent_id: "", agent_name: "" }), null);
  assert.equal(savedBy({}), null);
  assert.equal(savedBy({ agent_id: "a1", agent_name: "" }), null);
});

test("sharedTitle: the office's name, nothing for the company", () => {
  assert.equal(sharedTitle({ scope: "office", office_name: "Legal" }), "Legal");
  assert.equal(sharedTitle({ scope: "company" }), null);
});
