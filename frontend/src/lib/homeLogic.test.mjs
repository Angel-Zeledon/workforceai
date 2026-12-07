// Unit tests of the home levels (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { normalizeHome, pickAgent, leadOffice } from "./homeLogic.ts";

test("normalizeHome: an employee with several agents", () => {
  const h = normalizeHome({ view: "simple", level: "person", agent_id: "a", agent_ids: ["a", "b"], office_ids: [] });
  assert.equal(h.level, "person"); assert.equal(h.view, "simple"); assert.deepEqual(h.agent_ids, ["a", "b"]); assert.equal(h.agent_id, "a");
});

test("normalizeHome: an older backend (view + agent_id only) is a person with one agent", () => {
  const h = normalizeHome({ view: "simple", agent_id: "x" });
  assert.equal(h.level, "person"); assert.deepEqual(h.agent_ids, ["x"]);
  assert.equal(normalizeHome({ view: "full", agent_id: "" }).level, "direction");
});

test("normalizeHome: a lead lands on their offices; without offices it is the full office", () => {
  const h = normalizeHome({ view: "full", level: "department", agent_ids: [], office_ids: ["o1", "o2"] });
  assert.equal(h.level, "department"); assert.deepEqual(h.office_ids, ["o1", "o2"]);
  assert.equal(normalizeHome({ level: "department", office_ids: [] }).level, "direction");
});

test("normalizeHome: direction, null and garbage are the full office", () => {
  assert.equal(normalizeHome({ view: "full", level: "direction" }).view, "full");
  assert.equal(normalizeHome(null).level, "direction");
  assert.equal(normalizeHome("x").view, "full");
  assert.equal(normalizeHome({ view: "simple", level: "person", agent_ids: [] }).view, "full"); // nobody to talk to
});

test("pickAgent: the picked one while it is theirs, else the first", () => {
  assert.equal(pickAgent(["a", "b"], "b"), "b");
  assert.equal(pickAgent(["a", "b"], "z"), "a");
  assert.equal(pickAgent(["a", "b"], ""), "a");
  assert.equal(pickAgent([], "a"), "");
});

test("leadOffice: only a department lead has one", () => {
  assert.equal(leadOffice({ level: "department", office_ids: ["o1", "o2"] }), "o1");
  assert.equal(leadOffice({ level: "person", office_ids: [] }), "");
  assert.equal(leadOffice(null), "");
});
