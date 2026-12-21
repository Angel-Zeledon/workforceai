import test from "node:test";
import assert from "node:assert/strict";
import { noticeOf, quotaBar, toneOf, parseAmount, fieldOf, isDirty, money, originOf, deptField } from "./personQuotaLogic.ts";

test("the notice appears only when the quota is close or used up", () => {
  assert.equal(noticeOf({ state: "none" }), null);
  assert.equal(noticeOf({ state: "ok" }), null);
  assert.equal(noticeOf({ state: "near" }), "near");
  assert.equal(noticeOf({ state: "over" }), "over");
  assert.equal(noticeOf(null), null);
});

test("bar and tone", () => {
  assert.equal(quotaBar(-5), 0);
  assert.equal(quotaBar(250), 100);
  assert.equal(quotaBar(NaN), 0);
  assert.equal(quotaBar(42.5), 42.5);
  assert.equal(toneOf("over"), "err");
  assert.equal(toneOf("near"), "warn");
  assert.equal(toneOf("ok"), "ok");
  assert.equal(toneOf("none"), "mute");
});

test("typed amounts", () => {
  assert.deepEqual(parseAmount("", true), { ok: true, value: null }); // follow the default
  assert.deepEqual(parseAmount("", false), { ok: true, value: 0 });
  assert.deepEqual(parseAmount("12,5"), { ok: true, value: 12.5 });
  assert.deepEqual(parseAmount("0", true), { ok: true, value: 0 }); // no quota for them
  assert.equal(parseAmount("-1").ok, false);
  assert.equal(parseAmount("abc").ok, false);
  assert.equal(parseAmount("2000000").ok, false);
});

test("a person's field and whether it changed", () => {
  assert.equal(fieldOf({ custom: false, base_usd: 10 }), "");
  assert.equal(fieldOf({ custom: true, base_usd: 15 }), "15");
  assert.equal(isDirty({ custom: false, base_usd: 10 }, ""), false);
  assert.equal(isDirty({ custom: false, base_usd: 10 }, "10"), true); // an exception equal to the default is still an exception
  assert.equal(isDirty({ custom: true, base_usd: 15 }, "15"), false);
  assert.equal(isDirty({ custom: true, base_usd: 15 }, ""), true);
  assert.equal(isDirty({ custom: true, base_usd: 15 }, "x"), false);
});

test("money", () => {
  assert.equal(money(8.4), "$8.40");
  assert.equal(money(0), "$0.00");
});

test("whose limit the accounts of a department follow", () => {
  const all = [{ office_id: "rh", name: "RR. HH." }, { office_id: "nomina", name: "Nómina" }];
  assert.deepEqual(originOf({ office_id: "rh", from: "rh" }, all), { kind: "own" });
  assert.deepEqual(originOf({ office_id: "nomina", from: "rh" }, all), { kind: "above", name: "RR. HH." });
  assert.deepEqual(originOf({ office_id: "nomina", from: "rh" }, []), { kind: "above", name: "" }); // a leader does not see the one above
  assert.deepEqual(originOf({ office_id: "rh", from: "company" }, all), { kind: "company" });
});

test("the field of a department: its own limit, or empty when it follows another", () => {
  assert.deepEqual(deptField({ own_usd: null }), { custom: false, base_usd: 0 });
  assert.deepEqual(deptField({ own_usd: 40 }), { custom: true, base_usd: 40 });
});
