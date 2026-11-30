// Unit tests of the employee test helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  casesMissing, codeKey, costText, countsAsEvidence, draftError, exampleGroup, exampleKeys, progressPct, remainingExamples,
  runBlock, scoreTone, wouldLine,
} from "./employeeTestLogic.ts";

const limits = { min_cases: 3, max_cases: 10, title: 120, prompt: 2000, criterion: 1000 };

test("every role gets three ready examples, from its own group when it has one", () => {
  assert.equal(exampleGroup("sales"), "sales");
  assert.equal(exampleGroup("accounting"), "finance");
  assert.equal(exampleGroup("finance_treasury"), "finance");
  assert.equal(exampleGroup("software_engineer"), "generic");
  assert.equal(exampleGroup(undefined), "generic");
  const k = exampleKeys("sales");
  assert.equal(k.length, 3);
  assert.equal(k[0].prompt, "empTest.ex.sales.1.prompt");
  assert.equal(k[2].must_not, "empTest.ex.sales.3.mustNot");
});

test("an example already saved as a case is not offered again", () => {
  const ex = [{ prompt: "a" }, { prompt: "b" }, { prompt: "c" }];
  const left = remainingExamples(ex, [{ prompt: "  B " }], (e) => e.prompt);
  assert.deepEqual(left.map((e) => e.prompt), ["a", "c"]);
});

test("a draft needs a request and something to check", () => {
  assert.equal(draftError({ title: "", prompt: " ", must: "x", must_not: "" }, limits), "prompt");
  assert.equal(draftError({ title: "", prompt: "hola", must: " ", must_not: "" }, limits), "criteria");
  assert.equal(draftError({ title: "", prompt: "hola", must: "", must_not: "no prometer" }, limits), null);
  assert.equal(draftError({ title: "", prompt: "x".repeat(2001), must: "a", must_not: "" }, limits), "too_long");
});

test("the run button says why it is off", () => {
  const cases = (n) => Array.from({ length: n }, (_, i) => ({ id: String(i) }));
  assert.equal(casesMissing(1, 3), 2);
  assert.equal(casesMissing(5, 3), 0);
  assert.equal(runBlock({ cases: cases(2), running: null, limits }, null), "few_cases");
  assert.equal(runBlock({ cases: cases(3), running: { run_id: "r", total: 3, done: 1 }, limits }, null), "running");
  assert.equal(runBlock({ cases: cases(3), running: null, limits }, { can_run: false }), "stopped");
  assert.equal(runBlock({ cases: cases(3), running: null, limits }, { can_run: true }), null);
});

test("cost is readable and never hides a spend", () => {
  assert.equal(costText(0), "$0");
  assert.equal(costText(undefined), "$0");
  assert.equal(costText(0.004), "< $0.01");
  assert.equal(costText(0.12), "$0.12");
  assert.equal(costText(1.5), "$1.50");
});

test("score tones follow the trust ladder's bars", () => {
  assert.equal(scoreTone(80), "good");
  assert.equal(scoreTone(79), "mixed");
  assert.equal(scoreTone(50), "mixed");
  assert.equal(scoreTone(49), "bad");
});

test("system reasons are translated by code", () => {
  assert.equal(codeKey(""), "");
  assert.equal(codeKey("no_answer"), "empTest.code.no_answer");
  assert.equal(codeKey("blocked:kill_switch_active"), "empTest.code.blocked");
});

test("only a complete run with enough graded cases is evidence for the trust ladder", () => {
  assert.equal(countsAsEvidence({ status: "done", passed: 2, failed: 1 }, 3), true);
  assert.equal(countsAsEvidence({ status: "incomplete", passed: 2, failed: 1 }, 3), false);
  assert.equal(countsAsEvidence({ status: "done", passed: 1, failed: 1 }, 3), false);
});

test("what it would have done reads as one line, and progress is bounded", () => {
  assert.equal(wouldLine({ tool: "email", action: "send", recipients: ["ana@x.com"] }), "email · send → ana@x.com");
  assert.equal(wouldLine({ tool: "ledger", action: "make_payment" }), "ledger · make_payment");
  assert.equal(progressPct({ done: 1, total: 3 }), 33);
  assert.equal(progressPct({ done: 9, total: 3 }), 100);
  assert.equal(progressPct(null), 0);
});
