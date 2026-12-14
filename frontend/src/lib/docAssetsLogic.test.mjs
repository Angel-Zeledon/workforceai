// Unit tests of the playbook, tracked-changes and template rules (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { blankClause, changeCounts, cleanClauses, linesToList, listToLines, playbookProblem, resolvable, templateProblem, whoWhen } from "./docAssetsLogic.ts";
import { fileKind } from "./fileView.ts";

test("a playbook needs clauses with a type, no repeats and something to compare with", () => {
  assert.deepEqual(playbookProblem([]), { problem: "empty", index: -1 });
  assert.deepEqual(playbookProblem([blankClause()]), { problem: "type", index: 0 });
  const ok = { type: "Pagos", standard: "30 dias", fallbacks: [], red_lines: [] };
  assert.deepEqual(playbookProblem([ok, { ...ok, type: " pagos " }]), { problem: "repeated", index: 1 });
  assert.deepEqual(playbookProblem([{ type: "A", standard: "", fallbacks: ["x"], red_lines: [] }]), { problem: "content", index: 0 });
  assert.equal(playbookProblem([{ type: "A", standard: "", fallbacks: [], red_lines: ["nunca"] }]), null);
  assert.equal(playbookProblem([ok]), null);
});

test("lists are edited one per line and saved without blanks", () => {
  assert.deepEqual(linesToList(" a \n\n b\n"), ["a", "b"]);
  assert.equal(listToLines(["a", "b"]), "a\nb");
  assert.equal(listToLines(undefined), "");
  const [c] = cleanClauses([{ type: " T ", standard: " s ", fallbacks: [" x ", ""], red_lines: [""], notes: " n " }]);
  assert.deepEqual(c, { type: "T", standard: "s", notes: "n", fallbacks: ["x"], red_lines: [] });
});

test("changes are counted and only insertions and deletions can be resolved", () => {
  const cs = [
    { id: 1, kind: "insertion", author: "A", date: "2026-12-13T10:00:00Z", text: "x" },
    { id: 2, kind: "deletion", author: "A", date: "2026-12-13T10:00:00Z", text: "y" },
    { id: 3, kind: "comment", author: "A", date: "2026-12-13T10:00:00Z", text: "z" },
  ];
  assert.deepEqual(changeCounts(cs), { insertion: 1, deletion: 1, comment: 1, total: 2 });
  assert.equal(resolvable(cs).length, 2);
  assert.match(whoWhen(cs[0], "es"), /^A · /);
  assert.equal(whoWhen({ author: "B", date: "ayer" }), "B · ayer");
});

test("a template upload is refused for macros, wrong type and size, with the reason", () => {
  assert.equal(templateProblem("marca.potx", 1000), null);
  assert.equal(templateProblem("marca.PPTX", 1000), null);
  assert.equal(templateProblem("marca.pptm", 1000), "macros");
  assert.equal(templateProblem("marca.potm", 1000), "macros");
  assert.equal(templateProblem("marca.docx", 1000), "type");
  assert.equal(templateProblem("marca.potx", 0), "size");
  assert.equal(templateProblem("marca.potx", 21 << 20), "size");
});

test("a presentation opens in the slides viewer", () => {
  assert.equal(fileKind("plan.pptx"), "deck");
});
