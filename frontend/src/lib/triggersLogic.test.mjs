import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  RUN_REASONS, runReasonKey, kindKey, triggerState, hasSecret, emptyTriggerDraft, triggerIssue, triggerBody, triggerPatch, draftOf, toggleIn,
} from "./triggersLogic.ts";

const here = (p) => new URL(p, import.meta.url);
const CATS = Object.fromEntries(["es", "en", "pt"].map((l) => [l, JSON.parse(readFileSync(here(`./i18n/${l}.json`), "utf8"))]));

test("every Skip* reason of the backend is mapped and has a sentence in es/en/pt", () => {
  const src = readFileSync(here("../../../backend/internal/triggers/types.go"), "utf8");
  const found = [...src.matchAll(/^\s*Skip\w+\s*=\s*"([a-z_]+)"/gm)].map((m) => m[1]);
  assert.ok(found.length >= 20, `found ${found.length} Skip constants`);
  for (const r of found) {
    assert.ok(RUN_REASONS.includes(r), `reason ${r} is not in RUN_REASONS`);
    for (const l of Object.keys(CATS)) assert.ok(CATS[l][runReasonKey(r)], `${l}: ${runReasonKey(r)}`);
  }
  for (const r of RUN_REASONS) assert.ok(found.includes(r), `${r} is not a backend reason`);
});

test("unknown and empty reasons", () => {
  assert.equal(runReasonKey(""), "");
  assert.equal(runReasonKey(undefined), "");
  assert.equal(runReasonKey("zzz"), "trg.reason.unknown");
  for (const l of Object.keys(CATS)) assert.ok(CATS[l]["trg.reason.unknown"]);
});

test("kinds have a label in every language", () => {
  for (const k of ["webhook", "connector_event", "folder", "other"]) for (const l of Object.keys(CATS)) assert.ok(CATS[l][kindKey(k)], `${l}: ${kindKey(k)}`);
});

test("state: a pause by the system wins over the switch", () => {
  assert.equal(triggerState({ enabled: true, paused_reason: "loop_suspected" }), "paused");
  assert.equal(triggerState({ enabled: false }), "off");
  assert.equal(triggerState({ enabled: true }), "on");
  assert.equal(hasSecret("folder"), false);
  assert.equal(hasSecret("webhook"), true);
});

const ok = (over = {}) => ({ ...emptyTriggerDraft(), name: "Facturas", instruction: "Revisa la factura", ...over });

test("validation", () => {
  assert.equal(triggerIssue(ok()), null);
  assert.equal(triggerIssue(ok({ name: " " })), "name_required");
  assert.equal(triggerIssue(ok({ instruction: "" })), "instruction_required");
  assert.equal(triggerIssue(ok({ kind: "folder" })), "folder_required");
  assert.equal(triggerIssue(ok({ kind: "folder", folder_path: "/Facturas" })), null);
  assert.equal(triggerIssue(ok({ kind: "connector_event" })), "connection_required");
  assert.equal(triggerIssue(ok({ kind: "connector_event", connection_id: "c1" })), "events_required");
  assert.equal(triggerIssue(ok({ kind: "connector_event", connection_id: "c1", event_types: ["invoice.overdue"] })), null);
  assert.equal(triggerIssue(ok({ max_per_hour: 0 })), "rate_range");
  assert.equal(triggerIssue(ok({ max_per_hour: 61 })), "rate_range");
  assert.equal(triggerIssue(ok({ cooldown_seconds: 3601 })), "cooldown_range");
  assert.equal(triggerIssue(ok({ cooldown_seconds: 0 })), null);
  for (const i of ["name_required", "name_long", "instruction_required", "instruction_long", "folder_required", "connection_required", "events_required", "rate_range", "cooldown_range"])
    for (const l of Object.keys(CATS)) assert.ok(CATS[l][`trg.err.${i}`], `${l}: trg.err.${i}`);
});

test("body only carries what the kind uses", () => {
  const w = triggerBody(ok());
  assert.equal(w.folder_path, undefined);
  assert.equal(w.connection_id, undefined);
  const f = triggerBody(ok({ kind: "folder", folder_path: " /A ", allow_agent_events: true }));
  assert.equal(f.folder_path, "/A");
  assert.equal(f.allow_agent_events, true);
  const c = triggerBody(ok({ kind: "connector_event", connection_id: "c1", event_types: ["a"], folder_path: "/x" }));
  assert.deepEqual(c.event_types, ["a"]);
  assert.equal(c.folder_path, undefined);
});

test("patch only has the changes", () => {
  const t = { id: "1", office_id: "o", name: "A", kind: "folder", instruction: "x", enabled: true, max_per_hour: 10, cooldown_seconds: 60, folder_path: "/a", event_types: [], allow_agent_events: false, created_at: "" };
  assert.deepEqual(triggerPatch(t, draftOf(t)), {});
  assert.deepEqual(triggerPatch(t, { ...draftOf(t), name: "B", max_per_hour: 5 }), { name: "B", max_per_hour: 5 });
});

test("toggleIn", () => {
  assert.deepEqual(toggleIn(["a"], "b"), ["a", "b"]);
  assert.deepEqual(toggleIn(["a", "b"], "a"), ["b"]);
});
