// Unit tests of the evidence helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  canSendAnswer, criterionKey, daysLeft, exceptionStatus, expiryTitleKey, orderCriteria, sampleText, shadowProgress, shadowStep, triggerKey,
} from "./promotionEvidence.ts";

test("a pass rate always carries its sample size", () => {
  assert.deepEqual(sampleText({ key: "employee_test", sample: { good: 19, of: 20, needed: 20 } }), { key: "evidence.sample.cases", vars: { good: 19, of: 20, needed: 20 } });
  // too few cases: it says how many are needed instead of boasting a percentage
  assert.equal(sampleText({ key: "employee_test", sample: { good: 5, of: 5, needed: 20 } }).key, "evidence.sample.cases_few");
  assert.equal(sampleText({ key: "real_cases", sample: { good: 8, of: 24, needed: 5 } }).key, "evidence.sample.real");
  assert.equal(sampleText({ key: "shadow", sample: { good: 3, of: 4, needed: 20 } }).key, "evidence.sample.shadow_few");
  assert.equal(sampleText({ key: "shadow", sample: { good: 19, of: 20, needed: 20 } }).key, "evidence.sample.shadow");
  assert.equal(sampleText({ key: "quality" }), null);
});

test("information-only criteria go last and the evidence rules have their own words", () => {
  const cs = [{ key: "decisions", info: true }, { key: "employee_test" }, { key: "approval_rate", info: true }, { key: "shadow" }];
  assert.deepEqual(orderCriteria(cs).map((c) => c.key), ["employee_test", "shadow", "decisions", "approval_rate"]);
  assert.equal(criterionKey("shadow"), "evidence.criterion.shadow");
  assert.equal(criterionKey("quality"), "trust.criterion.quality");
  assert.equal(triggerKey("regression_failed"), "evidence.trigger.regression_failed");
  assert.equal(triggerKey("rejection_burst"), "trust.trigger.rejection_burst");
});

test("shadow mode: the person writes first, then sees the proposal, then compares", () => {
  assert.equal(shadowStep(null), "idle");
  assert.equal(shadowStep({ status: "open" }), "write");
  assert.equal(shadowStep({ status: "answered" }), "compare");
  assert.equal(shadowStep({ status: "compared" }), "done");
  assert.equal(canSendAnswer("  "), false);
  assert.equal(canSendAnswer("ok"), false);
  assert.equal(canSendAnswer("Lo aprobaría"), true);
  assert.equal(shadowProgress({ target: 20, done: 0, agreed: 0 }).key, "evidence.shadow.progress0");
  assert.deepEqual(shadowProgress({ target: 20, done: 12, agreed: 11 }), { key: "evidence.shadow.progress", vars: { done: 12, target: 20, agreed: 11 } });
});

test("exceptions that raise autonomy say when they end", () => {
  const now = Date.parse("2026-12-07T12:00:00Z");
  const day = 86_400_000;
  assert.equal(daysLeft(undefined, now), null);
  assert.equal(daysLeft(new Date(now + 10 * day).toISOString(), now), 10);
  assert.deepEqual(exceptionStatus("active", new Date(now + 40 * day).toISOString(), now), { key: "evidence.exception.until", vars: { days: 40 } });
  assert.deepEqual(exceptionStatus("active", new Date(now + 5 * day).toISOString(), now), { key: "evidence.exception.ending", vars: { days: 5 } });
  assert.equal(exceptionStatus("expired", undefined, now).key, "evidence.exception.expired");
  assert.equal(exceptionStatus("proposed", undefined, now).key, "evidence.exception.proposed");
  assert.equal(exceptionStatus("active", undefined, now), null);
  assert.equal(expiryTitleKey("renewal"), "evidence.needs.renewal");
  assert.equal(expiryTitleKey("expiring"), "evidence.needs.expiring");
});
