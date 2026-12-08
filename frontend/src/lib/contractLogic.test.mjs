// Unit tests of the contract screen logic (run: node --test src/lib/contractLogic.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { barPercent, limitText, money, poolKey, ruleKey, stateKey } from "./contractLogic.ts";

test("money is in the contract's currency, not in dollars of cost", () => {
  assert.match(money(1500, "MXN", "en"), /MX\$|MXN/);
  assert.doesNotMatch(money(1500, "MXN", "en"), /^\$/);
  assert.match(money(2000, "USD", "en"), /\$2,000/);
  assert.match(money(10, "XXXXXXXX", "es"), /10/); // an unknown currency never breaks the screen
});

test("the overage rule has a plain sentence, an unknown rule is the safe one", () => {
  assert.equal(ruleKey("bill_excess"), "corpplan.rule.bill_excess");
  assert.equal(ruleKey("warn_and_approve"), "corpplan.rule.warn_and_approve");
  assert.equal(ruleKey("whatever"), "corpplan.rule.warn_and_approve");
});

test("pool title and state keys", () => {
  assert.equal(poolKey("annual"), "corpplan.pool.annual");
  assert.equal(poolKey("monthly"), "corpplan.pool.monthly");
  assert.equal(poolKey(""), "");
  assert.equal(stateKey("over"), "corpplan.state.over");
});

test("the bar stops at 100 even when the consumption passes the pool", () => {
  assert.equal(barPercent(133.4), 100);
  assert.equal(barPercent(-5), 0);
  assert.equal(barPercent(42.4), 42);
});

test("a limit of zero reads as no limit", () => {
  assert.equal(limitText(0, "Sin límite"), "Sin límite");
  assert.equal(limitText(500, "Sin límite"), "500");
});
