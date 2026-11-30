// Unit tests of the one-line trigger status on the data inbox card (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_TRIGGER_PER_HOUR, triggerSummary } from "./dataInboxLogic.ts";

const names = {
  offices: [{ id: "o-gen", name: "General", general: true }, { id: "o-ventas", name: "Ventas" }],
  agents: [{ id: "a-ana", name: "Ana" }],
};
const trig = (over = {}) => ({ enabled: true, instruction: "Clasifica", office_id: "", agent_id: "", max_per_hour: 5, ...over });

test("a chosen agent is the target, even when an office is also set", () => {
  const s = triggerSummary(trig({ agent_id: "a-ana", office_id: "o-ventas" }), names);
  assert.deepEqual(s.target, { kind: "agent", name: "Ana" });
  assert.equal(s.perHour, 5);
});

test("a chosen agent that is not in the list is unknown, not replaced by the office", () => {
  const s = triggerSummary(trig({ agent_id: "a-gone", office_id: "o-ventas" }), names);
  assert.equal(s.target, null);
});

test("with no agent, the chosen office is the target", () => {
  assert.deepEqual(triggerSummary(trig({ office_id: "o-ventas" }), names).target, { kind: "office", name: "Ventas" });
});

test("with no office and no agent, the general office is the target", () => {
  assert.deepEqual(triggerSummary(trig(), names).target, { kind: "office", name: "General" });
});

test("an office that is not visible to this viewer gives an unknown target", () => {
  assert.equal(triggerSummary(trig({ office_id: "o-hidden" }), names).target, null);
});

test("names not loaded yet give an unknown target, without crashing", () => {
  assert.equal(triggerSummary(trig(), { offices: [], agents: [] }).target, null);
});

test("the hourly cap is the saved one; a missing or invalid cap falls back to the default", () => {
  assert.equal(triggerSummary(trig({ max_per_hour: 12 }), names).perHour, 12);
  assert.equal(triggerSummary(trig({ max_per_hour: 0 }), names).perHour, DEFAULT_TRIGGER_PER_HOUR);
  assert.equal(triggerSummary(trig({ max_per_hour: undefined }), names).perHour, DEFAULT_TRIGGER_PER_HOUR);
  assert.equal(triggerSummary(trig({ max_per_hour: 2.5 }), names).perHour, DEFAULT_TRIGGER_PER_HOUR);
});
