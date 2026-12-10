// Unit tests of the sources-of-a-deliverable helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { groupSources, shortHash, signedReviewers, sourceLabel, sourcesState } from "./sourcesLogic.ts";

test("a financial deliverable without sources is a warning, a non-financial one says nothing", () => {
  assert.equal(sourcesState(null), "none");
  assert.equal(sourcesState({}), "none");
  assert.equal(sourcesState({ no_sources: true, sources: [] }), "missing");
  assert.equal(sourcesState({ no_sources: true, sources: null }), "missing");
  assert.equal(sourcesState({ sources: [{ kind: "task" }] }), "listed");
  // sources win over the flag: never a warning next to a list
  assert.equal(sourcesState({ no_sources: true, sources: [{ kind: "file" }] }), "listed");
});

test("shortHash only shows real hex digests", () => {
  assert.equal(shortHash("ABCDEF0123456789abcdef"), "abcdef012345");
  assert.equal(shortHash("forged!"), "");
  assert.equal(shortHash(undefined), "");
});

test("labels name what the person recognizes", () => {
  assert.equal(sourceLabel({ kind: "file", path: "/finanzas/pagos.xlsx" }), "pagos.xlsx");
  assert.equal(sourceLabel({ kind: "file", title: "Pagos", path: "/x/y.csv" }), "Pagos");
  assert.equal(sourceLabel({ kind: "conn", tool: "email", provider: "google_gmail" }), "email · google_gmail");
  assert.equal(sourceLabel({ kind: "task", title: "Paso previo" }), "Paso previo");
});

test("groups come in reading order", () => {
  const g = groupSources([{ kind: "task" }, { kind: "file", path: "/a" }, { kind: "memory" }, { kind: "conn" }, { kind: "file", path: "/b" }, { kind: "otro" }]);
  assert.deepEqual(g.map((x) => x.kind), ["file", "conn", "memory", "task", "otro"]);
  assert.equal(g[0].items.length, 2);
  assert.deepEqual(groupSources(null), []);
});

test("only a decision of a person counts as a review", () => {
  const rv = signedReviewers({ reviewed_by: [{ kind: "signoff", by: ["u1"], at: "2026-12-09T10:00:00Z" }, { kind: "signoff", by: [], at: "x" }, { kind: "x", at: "y" }] });
  assert.equal(rv.length, 1);
  assert.deepEqual(signedReviewers(null), []);
});
