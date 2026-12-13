import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  RUN_REASONS, runReasonKey, kindKey, triggerState, hasSecret, emptyTriggerDraft, triggerIssue, triggerBody, triggerPatch, draftOf, toggleIn,
  cronIssue, fieldValues, buildCron, scheduleOfCron, DEFAULT_SCHEDULE, defaultZone, isKnownZone, zoneOptions, TRIGGER_ZONES, fmtInZone, scheduleSummary,
  officeAgentChoices, agentOutsideOffice,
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
  for (const k of ["webhook", "connector_event", "folder", "schedule", "other"]) for (const l of Object.keys(CATS)) assert.ok(CATS[l][kindKey(k)], `${l}: ${kindKey(k)}`);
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
  for (const i of ["name_required", "name_long", "instruction_required", "instruction_long", "folder_required", "connection_required", "events_required", "rate_range", "cooldown_range", "cron_invalid", "cron_gap", "zone_invalid"])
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

test("cron: valid expressions, names, ranges and steps", () => {
  for (const c of ["0 9 * * mon-fri", "0 9 * * 1-5", "*/5 * * * *", "0,30 8-18 * * *", "15 10 1 jan,jul *", "0 0 1 * *", "0 */2 * * *", "0 9 * * MON", "0 9 * * 7", "10/15 * * * *"])
    assert.equal(cronIssue(c), null, c);
});

test("cron: the minute field keeps at least 5 minutes between values", () => {
  assert.equal(cronIssue("*/2 * * * *"), "gap");
  assert.equal(cronIssue("*/4 * * * *"), "gap");
  assert.equal(cronIssue("*/5 * * * *"), null);
  assert.equal(cronIssue("0,3 * * * *"), "gap");
  assert.equal(cronIssue("0,5 * * * *"), null);
  assert.equal(cronIssue("1-10 * * * *"), "gap");
  assert.equal(cronIssue("* * * * *"), "gap");
});

test("cron: malformed fields are named", () => {
  assert.equal(cronIssue(""), "fields");
  assert.equal(cronIssue("0 9 * *"), "fields");
  assert.equal(cronIssue("0 9 * * * *"), "fields");
  assert.equal(cronIssue("60 9 * * *"), "minute");
  assert.equal(cronIssue("0 24 * * *"), "hour");
  assert.equal(cronIssue("0 9 0 * *"), "day");
  assert.equal(cronIssue("0 9 32 * *"), "day");
  assert.equal(cronIssue("0 9 * 13 *"), "month");
  assert.equal(cronIssue("0 9 * foo *"), "month");
  assert.equal(cronIssue("0 9 * * funday"), "weekday");
  assert.equal(cronIssue("0 9 * * 8"), "weekday");
  assert.equal(cronIssue("0 9 * * fri-mon"), "weekday");
  assert.equal(cronIssue("*/0 * * * *"), "minute");
  assert.equal(cronIssue("0 9 * * 1,,2"), "weekday");
});

test("cron: values of a field", () => {
  assert.deepEqual(fieldValues("*/15", 0), [0, 15, 30, 45]);
  assert.deepEqual(fieldValues("mon-fri", 4), [1, 2, 3, 4, 5]);
  assert.deepEqual(fieldValues("7", 4), [0]);
  assert.deepEqual(fieldValues("dec", 3), [12]);
  assert.equal(fieldValues("a", 0), null);
});

test("builder: presets give the cron and read it back", () => {
  const s = (o) => ({ ...DEFAULT_SCHEDULE, ...o });
  assert.equal(buildCron(s({})), "0 9 * * mon-fri");
  assert.equal(buildCron(s({ mode: "daily", time: "18:30" })), "30 18 * * *");
  assert.equal(buildCron(s({ mode: "weekly", weekday: 5, time: "08:05" })), "5 8 * * fri");
  assert.equal(buildCron(s({ mode: "monthly", day: 15, time: "07:00" })), "0 7 15 * *");
  assert.equal(buildCron(s({ mode: "every", unit: "minutes", every: 10 })), "*/10 * * * *");
  assert.equal(buildCron(s({ mode: "every", unit: "hours", every: 3 })), "0 */3 * * *");
  assert.equal(buildCron(s({ mode: "advanced", advanced: "  0   9 * *  mon " })), "0 9 * * mon");
  assert.equal(buildCron(s({ time: "" })), "");
  for (const o of [{}, { mode: "daily", time: "18:30" }, { mode: "weekly", weekday: 5, time: "08:05" }, { mode: "monthly", day: 15, time: "07:00" }, { mode: "every", unit: "minutes", every: 10 }, { mode: "every", unit: "hours", every: 3 }]) {
    const c = buildCron(s(o));
    assert.equal(cronIssue(c), null, c);
    assert.equal(buildCron(scheduleOfCron(c)), c, c);
  }
  assert.equal(scheduleOfCron("0 9 * * 1-5").mode, "weekdays");
  assert.equal(scheduleOfCron("0,30 8-18 * * *").mode, "advanced");
  assert.equal(scheduleOfCron("*/2 * * * *").mode, "advanced");
  assert.equal(scheduleOfCron("").mode, "weekdays");
});

test("builder: summary key and variables", () => {
  assert.deepEqual(scheduleSummary(DEFAULT_SCHEDULE), { key: "trg.sched.sum.weekdays", vars: { time: "09:00" } });
  assert.equal(scheduleSummary({ ...DEFAULT_SCHEDULE, mode: "every", unit: "hours", every: 2 }).key, "trg.sched.sum.hours");
  assert.equal(scheduleSummary({ ...DEFAULT_SCHEDULE, mode: "advanced", advanced: "0 9 * * 1" }).vars.cron, "0 9 * * 1");
  for (const k of ["weekdays", "daily", "weekly", "monthly", "hours", "minutes", "advanced"]) for (const l of Object.keys(CATS)) assert.ok(CATS[l][`trg.sched.sum.${k}`], `${l}: sum.${k}`);
  for (let i = 0; i < 7; i++) for (const l of Object.keys(CATS)) assert.ok(CATS[l][`trg.sched.dow.${i}`], `${l}: dow.${i}`);
});

test("schedule: zone, validation, body and patch", () => {
  assert.equal(defaultZone("America/Bogota"), "America/Bogota");
  assert.equal(defaultZone("Asia/Tokyo"), "UTC");
  assert.ok(TRIGGER_ZONES.includes("Europe/Madrid"));
  assert.ok(isKnownZone("Asia/Tokyo"));
  assert.equal(isKnownZone("Mars/Base"), false);
  assert.deepEqual(zoneOptions("Asia/Tokyo").slice(-1), ["Asia/Tokyo"]);
  assert.equal(zoneOptions("UTC").length, TRIGGER_ZONES.length);
  const d = ok({ kind: "schedule", timezone: "America/Mexico_City" });
  assert.equal(triggerIssue(d), null);
  assert.equal(triggerIssue({ ...d, timezone: "" }), "zone_invalid");
  assert.equal(triggerIssue({ ...d, timezone: "Mars/Base" }), "zone_invalid");
  assert.equal(triggerIssue({ ...d, sched: { ...d.sched, mode: "every", unit: "minutes", every: 2 } }), "cron_gap");
  assert.equal(triggerIssue({ ...d, sched: { ...d.sched, mode: "advanced", advanced: "0 9 * *" } }), "cron_invalid");
  const b = triggerBody(d);
  assert.equal(b.cron, "0 9 * * mon-fri");
  assert.equal(b.timezone, "America/Mexico_City");
  assert.equal(triggerBody(ok()).cron, undefined);
  const t = { id: "1", office_id: "o", name: "Diario", kind: "schedule", instruction: "x", enabled: true, max_per_hour: 10, cooldown_seconds: 60, cron: "0 9 * * mon-fri", timezone: "UTC", event_types: [], allow_agent_events: false, created_at: "" };
  assert.deepEqual(triggerPatch(t, draftOf(t)), {});
  assert.deepEqual(triggerPatch(t, { ...draftOf(t), timezone: "Europe/Madrid", sched: { ...draftOf(t).sched, mode: "daily" } }), { cron: "0 9 * * *", timezone: "Europe/Madrid" });
  assert.equal(hasSecret("schedule"), false);
});

test("next run is written in the trigger's zone", () => {
  const iso = "2026-12-10T15:00:00Z";
  assert.match(fmtInZone(iso, "America/Mexico_City", "en"), /9:00.*America\/Mexico_City/);
  assert.match(fmtInZone(iso, "Europe/Madrid", "en"), /4:00.*Europe\/Madrid/);
  assert.equal(fmtInZone(undefined, "UTC", "en"), "");
  assert.equal(fmtInZone("nope", "UTC", "en"), "");
});

test("agent picker: only the agents of the department, by name", () => {
  const offices = [{ id: "o1", agents: ["b", "a", "a"] }, { id: "o2", agents: ["c"] }];
  const names = { a: "Ana", b: "Bruno", c: "Carla" };
  assert.deepEqual(officeAgentChoices(offices, "o1", names, "Sin nombre"), [{ id: "a", name: "Ana" }, { id: "b", name: "Bruno" }]);
  assert.deepEqual(officeAgentChoices(offices, "zz", names, "?"), []);
  assert.deepEqual(officeAgentChoices(offices, "o2", {}, "Sin nombre"), [{ id: "c", name: "Sin nombre" }]);
  const ch = officeAgentChoices(offices, "o1", names, "?");
  assert.equal(agentOutsideOffice("", ch), false);
  assert.equal(agentOutsideOffice("a", ch), false);
  assert.equal(agentOutsideOffice("c", ch), true);
  assert.equal(triggerBody(ok({ agent_id: "a" })).agent_id, "a");
  assert.equal(triggerBody(ok()).agent_id, "");
  const t = { id: "1", office_id: "o", name: "A", kind: "folder", instruction: "x", agent_id: "a", enabled: true, max_per_hour: 10, cooldown_seconds: 60, folder_path: "/a", event_types: [], allow_agent_events: false, created_at: "" };
  assert.deepEqual(triggerPatch(t, { ...draftOf(t), agent_id: "" }), { agent_id: "" });
});

test("signing instructions describe the v2 scheme in every language", () => {
  for (const l of Object.keys(CATS)) {
    const all = ["step1", "step2", "step3", "legacy"].map((k) => CATS[l][`trg.secret.${k}`]).join(" ");
    assert.ok(all.includes("v2"), `${l}: mentions v2`);
    assert.ok(all.includes("X-AIW-Signature") && all.includes("X-AIW-Timestamp") && all.includes("X-AIW-Event-Id") && all.includes("X-AIW-Event-Type"), `${l}: headers`);
    assert.ok(CATS[l]["trg.secret.legacy"].includes("2027"), `${l}: legacy date`);
  }
});
