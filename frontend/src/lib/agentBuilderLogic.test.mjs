// Unit tests of the "Crear un agente" helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { blankSpec, codeKey, errKey, firstIncomplete, formatFromName, importFileProblem, levelsUpTo, nextStep, prevStep, problemKeys, stepMissing, toggleTool, toolGroups, unmappedLines, blockingFindings } from "./agentBuilderLogic.ts";

test("the first step asks for name, purpose and instructions", () => {
  assert.equal(stepMissing("what", blankSpec()).length, 3);
  const s = { ...blankSpec(), name: "A", purpose: "p", instructions: "i" };
  assert.equal(firstIncomplete(s), null);
  assert.equal(firstIncomplete(blankSpec()), "what");
});

test("steps never leave the ends", () => {
  assert.equal(prevStep("what"), "what");
  assert.equal(nextStep("review"), "review");
});

test("levels offered stop at the ceiling of the department", () => {
  assert.deepEqual(levelsUpTo("approve_each"), ["suggest", "approve_each"]);
  assert.deepEqual(levelsUpTo(""), ["suggest", "approve_each"]);
  assert.equal(levelsUpTo("autonomous").length, 4);
});

test("tools toggle and destructive ones are never offered as a group", () => {
  const tools = [{ connection_id: "c", capability: "a", class: "READ" }, { connection_id: "c", capability: "d", class: "DESTRUCTIVE" }];
  assert.deepEqual(toolGroups(tools).map((g) => g.cls), ["READ"]);
  const s = toggleTool(blankSpec(), tools[0]);
  assert.equal(s.tools.length, 1);
  assert.equal(toggleTool(s, tools[0]).tools.length, 0);
});

test("codes become catalog keys, never raw text", () => {
  assert.equal(codeKey("tool_not_allowed"), "builder.code.tool_not_allowed");
  assert.equal(codeKey("SELECT * FROM x"), "builder.code.other");
  assert.equal(errKey({ status: 500 }), "builder.code.other");
  assert.equal(errKey({ status: 403 }), "builder.code.forbidden");
  assert.equal(errKey({ status: 413 }), "builder.code.file_too_large");
  assert.deepEqual(problemKeys([{ code: "name_required" }, { code: "name_required" }]), ["builder.code.name_required"]);
});

test("the import report groups repeats and finds blocking findings", () => {
  const l = unmappedLines([{ code: "operations_dropped" }, { code: "operations_dropped" }, { code: "weird" }]);
  assert.equal(l[0].count, 2);
  assert.equal(l[1].key, "builder.unmapped.other");
  assert.equal(blockingFindings([{ code: "x", severity: "warn", field: "f" }, { code: "y", severity: "block", field: "f" }]).length, 1);
});

test("files that cannot be sent are refused before sending", () => {
  assert.equal(importFileProblem({ name: "a.json", size: 0 }), "builder.code.file_empty");
  assert.equal(importFileProblem({ name: "a.json", size: 3 * 1024 * 1024 }), "builder.code.file_too_large");
  assert.equal(importFileProblem({ name: "a.exe", size: 10 }), "builder.import.type");
  assert.equal(importFileProblem({ name: "a.csv", size: 10 }), null);
  assert.equal(formatFromName("gems.csv"), "prompts");
  assert.equal(formatFromName("manifest.json"), "m365_manifest");
});
