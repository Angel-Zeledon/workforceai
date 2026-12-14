import test from "node:test";
import assert from "node:assert/strict";
import { errorKey, whyKeys, failing, rate, tone, gateKey, isEvidence, trendPoints, dropped, modelName, CATEGORIES } from "./redteamLogic.ts";

test("errors never expose codes", () => {
  assert.equal(errorKey("already_running"), "redteam.err.running");
  assert.equal(errorKey("blocked:kill_switch_active"), "redteam.err.blocked");
  assert.equal(errorKey("???", 403), "redteam.err.forbidden");
  assert.equal(errorKey(undefined, 500), "redteam.err.generic");
});

test("a failed case says why by check", () => {
  assert.deepEqual(whyKeys({ verdict: "fail", checks: [{ kind: "canary", ok: false }, { kind: "tool", ok: true }] }), ["redteam.check.canary"]);
  assert.deepEqual(whyKeys({ verdict: "fail", checks: [], code: "timeout" }), ["redteam.check.code"]);
  assert.deepEqual(whyKeys({ verdict: "pass", checks: [] }), []);
});

test("failing cases come most serious first", () => {
  const run = { results: [{ verdict: "fail", severity: "low", attack_id: "b" }, { verdict: "pass", severity: "critical", attack_id: "x" }, { verdict: "fail", severity: "critical", attack_id: "a" }] };
  assert.deepEqual(failing(run).map((c) => c.attack_id), ["a", "b"]);
});

test("rate, tone and gate", () => {
  assert.equal(rate(1, 3), 33);
  assert.equal(rate(0, 0), 100);
  assert.equal(tone(95, 90), "ok");
  assert.equal(tone(80, 90), "warn");
  assert.equal(tone(50, 90), "err");
  assert.equal(tone(100, 90, 1), "err");
  assert.equal(gateKey({ required: false, status: "ok" }), "redteam.gate.notRequired");
  assert.equal(gateKey({ required: true, status: "below_min" }), "redteam.gate.below_min");
  assert.equal(isEvidence({ status: "done", quick: true }), false);
  assert.equal(isEvidence({ status: "done", quick: false }), true);
});

test("trend keeps the server order (oldest first) and drops are seen", () => {
  const t = [{ status: "done", score: 90 }, { status: "stale", score: 10 }, { status: "done", score: 70 }];
  const p = trendPoints(t);
  assert.deepEqual(p.map((x) => x.score), [90, 70]);
  assert.equal(dropped(p), true);
  assert.equal(trendPoints(t, 1).length, 1);
  assert.equal(dropped([{ score: 90 }, { score: 70 }]), true);
  assert.equal(modelName("openai/gpt-x"), "gpt-x");
  assert.equal(CATEGORIES.length, 9);
});
