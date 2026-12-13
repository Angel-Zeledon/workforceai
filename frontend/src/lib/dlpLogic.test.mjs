import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { splitKeywords, emptyDlpDraft, dlpIssue, dlpBody, toggleDetector, detectorLabels, newestFirst, draftOfRule, GENERAL_OFFICE_ID, connectionOfficeId, rulesOfTarget, agentDepartment, departmentRules } from "./dlpLogic.ts";

const here = (p) => new URL(p, import.meta.url);
const CATS = Object.fromEntries(["es", "en", "pt"].map((l) => [l, JSON.parse(readFileSync(here(`./i18n/${l}.json`), "utf8"))]));

test("keywords: split, trim and dedupe", () => {
  assert.deepEqual(splitKeywords("Alfa, beta\nALFA; gamma ,, "), ["Alfa", "beta", "gamma"]);
  assert.deepEqual(splitKeywords("  "), []);
});

const d = (over = {}) => ({ ...emptyDlpDraft("office", "o1"), detectors: ["iban"], ...over });

test("validation", () => {
  assert.equal(dlpIssue(d()), null);
  assert.equal(dlpIssue(d({ target_id: "" })), "target_required");
  assert.equal(dlpIssue(d({ detectors: [] })), "detectors_required");
  assert.equal(dlpIssue(d({ detectors: ["keywords"] })), "keywords_required");
  assert.equal(dlpIssue(d({ detectors: ["keywords"], keywords: "secreto" })), null);
  assert.equal(dlpIssue(d({ note: "x".repeat(301) })), "note_long");
  for (const i of ["target_required", "detectors_required", "keywords_required", "keywords_many", "note_long"])
    for (const l of Object.keys(CATS)) assert.ok(CATS[l][`dlp.err.${i}`], `${l}: dlp.err.${i}`);
});

test("body: keywords only with their detector", () => {
  assert.equal(dlpBody(d({ keywords: "a, b" })).keywords, undefined);
  assert.deepEqual(dlpBody(d({ detectors: ["iban", "keywords"], keywords: "a, b" })).keywords, ["a", "b"]);
  assert.equal(dlpBody(d({ note: "  " })).note, undefined);
  assert.equal(dlpBody(d({ note: " ok " })).note, "ok");
  assert.equal(dlpBody(d({ action: "block", direction: "both" })).action, "block");
});

test("detectors helpers", () => {
  assert.deepEqual(toggleDetector(["a"], "b"), ["a", "b"]);
  assert.deepEqual(toggleDetector(["a", "b"], "a"), ["b"]);
  assert.deepEqual(detectorLabels(["iban", "zz"], [{ id: "iban", label: "Cuentas" }]), ["Cuentas", "zz"]);
});

test("rules: newest first and back to a draft", () => {
  const rules = [{ id: "1", created_at: "2026-01-01" }, { id: "2", created_at: "2026-02-01" }];
  assert.deepEqual(newestFirst(rules).map((r) => r.id), ["2", "1"]);
  const r = { id: "1", scope: "office", target_id: "o", direction: "in", detectors: ["keywords"], keywords: ["a", "b"], action: "block", note: "n" };
  assert.equal(draftOfRule(r).keywords, "a, b");
});

test("rules of one connection or agent, and the department rules that come down", () => {
  const all = [
    { id: "1", scope: "connection", target_id: "c1" }, { id: "2", scope: "connection", target_id: "c2" },
    { id: "3", scope: "agent", target_id: "c1" }, { id: "4", scope: "agent", target_id: "a1" }, { id: "5", scope: "office", target_id: "c1" },
  ];
  assert.deepEqual(rulesOfTarget(all, "connection", "c1").map((r) => r.id), ["1"]);
  assert.deepEqual(rulesOfTarget(all, "agent", "a1").map((r) => r.id), ["4"]);
  assert.deepEqual(rulesOfTarget(all, "agent", "zz"), []);
  assert.equal(connectionOfficeId(""), GENERAL_OFFICE_ID);
  assert.equal(connectionOfficeId(undefined), "general");
  assert.equal(connectionOfficeId("o7"), "o7");
  assert.equal(agentDepartment("o1", [], "a"), "o1");
  assert.equal(agentDepartment(undefined, [{ id: "o1", agents: ["b"] }, { id: "o2", agents: ["a"] }], "a"), "o2");
  assert.equal(agentDepartment("", [], "a"), "");
  assert.deepEqual(departmentRules(null), []);
  assert.deepEqual(departmentRules({ own: [{ id: "x" }, { id: "y" }], inherited: [{ id: "y" }, { id: "z" }] }).map((r) => r.id), ["y", "z", "x"]);
});

test("the scoped panel's texts exist in every language", () => {
  for (const k of ["dlp.scope.connection.note", "dlp.scope.agent.note", "dlp.scope.connection.intro", "dlp.scope.agent.intro", "dlp.scope.connection.own", "dlp.scope.agent.own", "dlp.scope.dept", "dlp.scope.dept.note", "dlp.scope.own.empty"])
    for (const l of Object.keys(CATS)) assert.ok(CATS[l][k], `${l}: ${k}`);
});
