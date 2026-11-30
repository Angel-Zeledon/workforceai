// Unit tests of the control plane helpers of the Agents screen (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { lastActivityByAgent, monthSpendByAgent, orgSwitchStatus, relativeAge } from "./controlPlaneLogic.ts";

test("last activity is the latest stamp of the agent's tasks, and absent without tasks", () => {
  const out = lastActivityByAgent([
    { agent_id: "a", created_at: "2026-11-01T10:00:00Z", started_at: "2026-11-01T10:05:00Z", finished_at: null },
    { agent_id: "a", created_at: "2026-11-02T09:00:00Z", started_at: null, finished_at: "2026-11-02T09:30:00Z" },
    { agent_id: "b", created_at: "bad", started_at: null, finished_at: null },
  ]);
  assert.equal(out.a, Date.parse("2026-11-02T09:30:00Z"));
  assert.equal("b" in out, false);
});

test("relative age", () => {
  const now = Date.parse("2026-11-30T12:00:00Z");
  assert.deepEqual(relativeAge(now - 20_000, now), { key: "cp.justNow" });
  assert.deepEqual(relativeAge(now - 5 * 60_000, now), { key: "stall.age.min", n: 5 });
  assert.deepEqual(relativeAge(now - 3 * 3600_000, now), { key: "stall.age.hours", n: 3 });
  assert.deepEqual(relativeAge(now - 3 * 86400_000, now), { key: "stall.age.days", n: 3 });
  assert.deepEqual(relativeAge(now + 60_000, now), { key: "cp.justNow" });
});

test("month spend only for agents the report knows", () => {
  assert.deepEqual(monthSpendByAgent([{ id: "a", month_spend_usd: 1.5 }, { id: "b", month_spend_usd: 0 }]), { a: 1.5, b: 0 });
  assert.deepEqual(monthSpendByAgent(null), {});
});

test("org switch status", () => {
  assert.equal(orgSwitchStatus(null), "unknown");
  assert.equal(orgSwitchStatus({}), "unknown");
  assert.equal(orgSwitchStatus({ kill_switch_level: "none", mode: "normal" }), "on");
  assert.equal(orgSwitchStatus({ kill_switch_level: "none", mode: "read_only" }), "readonly");
  assert.equal(orgSwitchStatus({ kill_switch_level: "freeze", mode: "normal" }), "freeze");
  assert.equal(orgSwitchStatus({ kill_switch_level: "lockdown", mode: "read_only" }), "lockdown");
});
