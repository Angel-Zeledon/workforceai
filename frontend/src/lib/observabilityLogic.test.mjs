import test from "node:test";
import assert from "node:assert/strict";
import { accessKey, budgetPct, errorCategoryKey, fmtMs, identityStateKey, parseTargetPct, pct, shortFingerprint, sloStatusKey, sloTone, sortRows, stepKey, topErrors, usd, versionNote } from "./observabilityLogic.ts";

test("a status has its sentence and tone; an unknown one reads as no data", () => {
  assert.equal(sloStatusKey("burned"), "obs.status.burned");
  assert.equal(sloStatusKey("lo-que-sea"), "obs.status.no_data");
  assert.equal(sloTone("ok"), "good");
  assert.equal(sloTone("at_risk"), "warn");
  assert.equal(sloTone("burned"), "bad");
  assert.equal(sloTone("no_data"), "neutral");
});

test("numbers are written the way a person reads them", () => {
  assert.equal(pct(0.9934), "99.3 %");
  assert.equal(pct(null), "-");
  assert.equal(budgetPct(0.5), 50);
  assert.equal(budgetPct(-1), 0);
  assert.equal(budgetPct(100000), 999);
  assert.equal(fmtMs(850), "850 ms");
  assert.equal(fmtMs(2400), "2.4 s");
  assert.equal(fmtMs(180000), "3 min");
  assert.equal(fmtMs(5400000), "1.5 h");
  assert.equal(fmtMs(undefined), "-");
  assert.equal(usd(0.0234), "$0.023");
  assert.equal(usd(12.5), "$12.50");
});

test("error categories: known ones keep their name, the rest is other, the most frequent first", () => {
  assert.equal(errorCategoryKey("timeout"), "obs.err.timeout");
  assert.equal(errorCategoryKey("Traceback (most recent call last)"), "obs.err.other");
  assert.deepEqual(topErrors({ tool: 1, timeout: 4, model: 0 }), [{ category: "timeout", count: 4 }, { category: "tool", count: 1 }]);
  assert.deepEqual(topErrors(null), []);
});

test("what is burned goes first, then what is at risk, then by budget spent", () => {
  const r = (name, status, budget_consumed) => ({ name, status, budget_consumed });
  const out = sortRows([r("c", "ok", 0.1), r("b", "at_risk", 0.8), r("a", "burned", 1.2), r("d", "burned", 3)]);
  assert.deepEqual(out.map((x) => x.name), ["d", "a", "b", "c"]);
});

test("an objective is a percentage between 0 and 100, both excluded", () => {
  assert.equal(parseTargetPct("99"), 99);
  assert.equal(parseTargetPct("99,5"), 99.5);
  assert.equal(parseTargetPct("100"), null);
  assert.equal(parseTargetPct("0"), null);
  assert.equal(parseTargetPct("abc"), null);
});

test("steps, access and identity states map to sentences", () => {
  assert.equal(stepKey("model_call"), "trace.step.model_call");
  assert.equal(stepKey("???"), "trace.step.other");
  assert.equal(accessKey("leader"), "trace.access.leader");
  assert.equal(accessKey("x"), "trace.access.other");
  assert.equal(identityStateKey("revoked"), "ident.state.revoked");
  assert.equal(identityStateKey("zzz"), "ident.state.unknown");
  assert.equal(shortFingerprint("ab12cd34ef56ab78cd90"), "ab12 cd34 ef56 ab78");
  assert.equal(shortFingerprint(undefined), "");
});

test("the version of the agent is shown only when the record carries a real one", () => {
  assert.equal(versionNote(3), 3);
  assert.equal(versionNote(0), null);
  assert.equal(versionNote(undefined), null);
  assert.equal(versionNote(-1), null);
  assert.equal(versionNote(1.5), null);
});
