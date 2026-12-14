// Unit tests of the Operations and IT logic (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  findingKey, orderFindings, canClose, confirmNeeds, slaTone, metricTrend, metricText, parseRows, cleanValues, FIELD_ACTIONS, validityTone, handoffReason,
} from "./opsitLogic.ts";
import { isOperationsOffice, isItOffice, visibleTabs } from "./departmentHomeLogic.ts";

test("operations and IT departments are recognised by name, in three languages, also below another department", () => {
  for (const n of ["Operaciones", "Logística", "Almacén", "Operations", "Armazém", "Comercio exterior", "Cadena de suministro › Almacén norte"]) assert.ok(isOperationsOffice(n), n);
  for (const n of ["TI", "IT", "Tecnología", "Sistemas", "Mesa de ayuda", "Service Desk", "Tecnologia da Informação"]) assert.ok(isItOffice(n), n);
  for (const n of ["Ventas", "Finanzas", "Legal", "RR. HH.", "Digital", "Titulares"]) { assert.ok(!isOperationsOffice(n), n); assert.ok(!isItOffice(n), n); }
});

test("findings: errors first, a close is blocked while an error stands, unknown codes get a generic line", () => {
  const fs = [{ level: "info", code: "verification_only" }, { level: "warn", code: "hs_confirm" }, { level: "error", code: "weight_mismatch" }];
  assert.deepEqual(orderFindings(fs).map((f) => f.level), ["error", "warn", "info"]);
  assert.equal(canClose(fs), false);
  assert.equal(canClose(fs.slice(0, 2)), true);
  assert.equal(findingKey("weight_mismatch"), "oi.f.weight_mismatch");
  assert.equal(findingKey("something_new"), "oi.f.other");
});

test("a capture is confirmed only after the doubtful cells and the warning were looked at", () => {
  assert.equal(confirmNeeds({ flags: [{}], warnings: [] }, false, false), "flags");
  assert.equal(confirmNeeds({ flags: [{}], warnings: ["not_a_count_sheet"] }, true, false), "warning");
  assert.equal(confirmNeeds({ flags: [{}], warnings: ["not_a_count_sheet"] }, true, true), null);
  assert.equal(confirmNeeds({ flags: [], warnings: [] }, false, false), null);
});

test("the SLA of a ticket: stopped is grey, breached is red, under an hour is amber", () => {
  assert.equal(slaTone({ stopped: true, resolve_breached: true, respond_breached: false }), "mute");
  assert.equal(slaTone({ stopped: false, resolve_breached: true, respond_breached: false }), "bad");
  assert.equal(slaTone({ stopped: false, resolve_breached: false, respond_breached: false, minutes_left: 30 }), "warn");
  assert.equal(slaTone({ stopped: false, resolve_breached: false, respond_breached: false, minutes_left: 500 }), "ok");
  assert.equal(slaTone(undefined), "mute");
});

test("metrics: better or worse depends on which way is good; neutral ones have no trend", () => {
  assert.equal(metricTrend({ value: 5, baseline: 10, good: "down" }), "better");
  assert.equal(metricTrend({ value: 15, baseline: 10, good: "down" }), "worse");
  assert.equal(metricTrend({ value: 15, baseline: 10, good: "up" }), "better");
  assert.equal(metricTrend({ value: 15, baseline: 10 }), null);
  assert.equal(metricTrend({ value: 10, baseline: 10, good: "up" }), null);
  assert.equal(metricText({ value: 87.4, unit: "pct" }, "es"), "87 %");
  assert.equal(metricText({ value: 3.26, unit: "hours" }, "es"), "3,3 h");
});

test("pasted tables: tab, semicolon or comma, blank lines ignored", () => {
  assert.deepEqual(parseRows("a\t1\n\nb\t2"), [["a", "1"], ["b", "2"]]);
  assert.deepEqual(parseRows("a;1\nb;2"), [["a", "1"], ["b", "2"]]);
  assert.deepEqual(parseRows("a,1"), [["a", "1"]]);
  assert.deepEqual(parseRows("   "), []);
  assert.deepEqual(cleanValues({ a: " ", b: "x" }), { b: "x" });
});

test("the field view offers the top actions and only photo-capable ones take a camera", () => {
  assert.deepEqual(FIELD_ACTIONS.map((a) => a.id), ["count", "delivery", "label", "notice", "ticket", "procedure"]);
  assert.ok(FIELD_ACTIONS.find((a) => a.id === "notice").voice && FIELD_ACTIONS.find((a) => a.id === "notice").photo);
  assert.ok(!FIELD_ACTIONS.find((a) => a.id === "ticket").photo);
  assert.equal(validityTone("expired"), "bad");
});

test("Mi departamento adds the Operations or IT tab only to those departments, and never to General", () => {
  const mk = (name, extra = {}) => visibleTabs({ can_manage: true, name, ...extra }, { admin: false });
  assert.ok(mk("Operaciones").includes("ops") && !mk("Operaciones").includes("it"));
  assert.ok(mk("Mesa de ayuda").includes("it"));
  assert.ok(!mk("Ventas").includes("ops") && !mk("Ventas").includes("it"));
  assert.ok(!mk("Operaciones", { general: true }).includes("ops"));
  assert.ok(!visibleTabs({ can_manage: false, name: "Operaciones" }, { admin: false }).includes("ops"));
});

test("a hand-off that could not be created from here says why with a known sentence, never the code", () => {
  assert.equal(handoffReason("no_write"), "oi.ho.why.no_write");
  assert.equal(handoffReason("blocked"), "oi.ho.why.blocked");
  assert.equal(handoffReason("weird"), "oi.ho.why.not_connected");
  assert.equal(handoffReason(undefined), "oi.ho.why.not_connected");
});
