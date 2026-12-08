import test from "node:test";
import assert from "node:assert/strict";
import { readImpact, hasAgentImpact, impactSentence, resetLabelKey, loosens, allowedLevels, parseRuleCap, sameRules, ruleErrorKey, levelRank } from "./overridesLogic.ts";

const t = (k, p = {}) => `${k}${Object.keys(p).length ? JSON.stringify(p) : ""}`;

test("an answer without impact is empty and says nothing", () => {
  const i = readImpact(undefined);
  assert.equal(hasAgentImpact(i), false);
  assert.equal(impactSentence(i, t), "override.impact.none");
  assert.equal(hasAgentImpact(readImpact({ changing: [], kept: [], agents_changing: 0, agents_kept: 0 })), false);
});

test("the sentence counts who changes and who keeps an own value", () => {
  const i = readImpact({ changing: [{ agent_id: "a" }], kept: [{ agent_id: "b" }], agents_changing: 3, agents_kept: 1 });
  assert.equal(hasAgentImpact(i), true);
  assert.equal(impactSentence(i, t), 'override.impact.changing{"n":3}override.impact.joinoverride.impact.kept.one{"n":1}');
  assert.equal(impactSentence(readImpact({ agents_changing: 1 }), t), 'override.impact.changing.one{"n":1}');
});

test("going back names where the value comes from", () => {
  assert.equal(resetLabelKey("departamento"), "override.reset.departamento");
  assert.equal(resetLabelKey("empresa"), "override.reset.empresa");
  assert.equal(resetLabelKey(undefined), "override.reset.puesto");
  assert.equal(resetLabelKey("agente"), "override.reset.puesto");
});

test("a leader may only tighten the rules of the department", () => {
  const cur = { default_level: "rules", spend_cap_usd: 50, nothing_leaves: true };
  assert.equal(loosens(cur, { ...cur, default_level: "approve_each", spend_cap_usd: 20 }), false);
  assert.equal(loosens(cur, { ...cur, default_level: "autonomous" }), true);
  assert.equal(loosens(cur, { ...cur, default_level: "" }), true);
  assert.equal(loosens(cur, { ...cur, spend_cap_usd: 80 }), true);
  assert.equal(loosens(cur, { ...cur, spend_cap_usd: 0 }), true);
  assert.equal(loosens(cur, { ...cur, nothing_leaves: false }), true);
  const none = { default_level: "", spend_cap_usd: 0, nothing_leaves: false };
  assert.equal(loosens(none, { ...none, spend_cap_usd: 10, nothing_leaves: true }), false);
  assert.equal(loosens(none, { ...none, default_level: "autonomous" }, "rules"), true, "the company's level is the bound when the department has none");
  assert.equal(loosens(none, { ...none, default_level: "autonomous" }), false);
});

test("the picker offers a leader nothing above the bound", () => {
  assert.deepEqual(allowedLevels(true, "rules", ""), ["suggest", "approve_each", "rules"]);
  assert.deepEqual(allowedLevels(true, "", "approve_each"), ["suggest", "approve_each"]);
  assert.equal(allowedLevels(false, "suggest", "").length, 4);
  assert.equal(levelRank("autonomous"), 4);
});

test("the cap box", () => {
  assert.equal(parseRuleCap(""), 0);
  assert.equal(parseRuleCap("25,5"), 25.5);
  assert.ok(Number.isNaN(parseRuleCap("mucho")));
  assert.equal(sameRules({ default_level: "", spend_cap_usd: 0, nothing_leaves: false }, { default_level: "", spend_cap_usd: 0, nothing_leaves: false }), true);
});

test("errors have their own sentence, never the code", () => {
  assert.equal(ruleErrorKey("limits_only_down"), "override.err.limits_only_down");
  assert.equal(ruleErrorKey("no_inherited_value"), "override.err.no_inherited_value");
  assert.equal(ruleErrorKey("boom"), "");
  assert.equal(ruleErrorKey(undefined), "");
});
