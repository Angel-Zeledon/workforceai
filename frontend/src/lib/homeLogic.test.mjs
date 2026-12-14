// Unit tests of the home levels (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs";
import { normalizeHome, pickAgent, leadOffice, suggestionKeys, chatSuggestionKeys, SUGGESTION_ROLES } from "./homeLogic.ts";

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

test("suggestionKeys: the simple view has its own example requests for the specialties with a pack, generic for the rest", () => {
  assert.deepEqual(suggestionKeys("hr"), ["simple.sug.hr.1", "simple.sug.hr.2", "simple.sug.hr.3"]);
  for (const r of ["operations", "support", "procurement", "marketing", "it_support", "analyst"]) assert.deepEqual(suggestionKeys(r), [1, 2, 3].map((i) => `deptpack.sug.${r}.${i}`));
  for (const r of ["assistant", "project_manager", ""]) assert.equal(suggestionKeys(r)[0], "simple.sug.generic.1");
});

test("suggestionKeys: every key exists in Spanish, English and Portuguese", () => {
  const roles = [...SUGGESTION_ROLES.simple, ...SUGGESTION_ROLES.deptpack, "generic-role"];
  for (const loc of ["es", "en", "pt"]) {
    const dict = JSON.parse(fs.readFileSync(new URL(`./i18n/${loc}.json`, import.meta.url), "utf8"));
    for (const r of roles) for (const k of suggestionKeys(r)) assert.ok(typeof dict[k] === "string" && dict[k].trim(), `${loc}: ${k}`);
  }
});

test("chatSuggestionKeys: four suggestions per role, all translated", () => {
  for (const loc of ["es", "en", "pt"]) {
    const dict = JSON.parse(fs.readFileSync(new URL(`./i18n/${loc}.json`, import.meta.url), "utf8"));
    for (const r of ["sales", "operations", ""]) {
      const keys = chatSuggestionKeys(r);
      assert.equal(keys.length, 4);
      for (const k of keys) assert.ok(typeof dict[k] === "string" && dict[k].trim(), `${loc}: ${k}`);
    }
  }
});

test("the specialties with example requests are the ones the backend gives a department (roles with a pack)", () => {
  const go = fs.readFileSync(new URL("../../../backend/internal/roles/professions.go", import.meta.url), "utf8");
  for (const r of [...SUGGESTION_ROLES.simple, ...SUGGESTION_ROLES.deptpack]) assert.ok(go.includes(`Roles: []string{"${r}"`), r);
});
