// Run: node --test src/lib/houseRulesLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { RULES_MAX, charCount, layerOf, restorable, rulesIssue, rulesLeft, versionKind } from "./houseRulesLogic.ts";

test("General is the company's layer; any other office has its own", () => {
  assert.deepEqual(layerOf("general", true), { scope: "company", ref: "" });
  assert.deepEqual(layerOf(undefined, false), { scope: "company", ref: "" });
  assert.deepEqual(layerOf("d-legal", false), { scope: "office", ref: "d-legal" });
});

test("characters are counted like the server does: code points, trimmed, one kind of line break", () => {
  assert.equal(charCount("  áé\r\nx  "), 4);
  assert.equal(charCount("😀".repeat(3)), 3);
  assert.equal(rulesLeft("a".repeat(10)), RULES_MAX - 10);
});

test("the limit and an unchanged text stop the save; clearing a written text is allowed", () => {
  assert.equal(rulesIssue("a".repeat(RULES_MAX + 1), ""), "long");
  assert.equal(rulesIssue("a".repeat(RULES_MAX), ""), null);
  assert.equal(rulesIssue(" igual\r\n", "igual"), "same");
  assert.equal(rulesIssue("", "algo"), null);
  assert.equal(rulesIssue("nuevo", "viejo"), null);
  assert.equal(rulesIssue("a".repeat(11), "", 10), "long");
});

test("history: a return to an earlier version is told apart, and the current one cannot be restored", () => {
  const v = (n, r) => ({ id: `v${n}`, scope: "company", ref: "", version: n, body: "x", author_id: "u", author_name: "Ana", created_at: "2026-12-06T10:00:00Z", restored_from: r });
  assert.equal(versionKind(v(3, 1)), "restored");
  assert.equal(versionKind(v(2)), "saved");
  assert.deepEqual(restorable([v(3, 1), v(2), v(1)]).map((x) => x.version), [2, 1]);
  assert.deepEqual(restorable([]), []);
});
