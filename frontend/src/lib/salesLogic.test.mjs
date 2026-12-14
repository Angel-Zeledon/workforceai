import test from "node:test";
import assert from "node:assert/strict";
import {
  isSalesDept, visibleSections, resolveSection, clockState, remainingParts, inboxOrder, batchable, byOwner, compToDraft, draftToComp, SALES_SECTIONS,
} from "./salesLogic.ts";

const NOW = Date.parse("2026-12-14T15:00:00Z");
const clock = (over = {}) => ({ due: "2026-12-14T20:00:00Z", paused: false, warned: false, breached: false, ...over });
const kase = (id, over = {}) => ({ id, number: id, office_id: "ventas", channel: "chat", customer: "Acme", subject: "x", category: "", priority: "normal", status: "open", messages: [],
  first_response: clock(), resolution: clock(), needs_person: false, created_at: "", updated_at: "", ...over });

test("the tab is for sales and customer-service departments, not for others", () => {
  for (const n of ["Ventas", "Servicio a clientes", "Soporte técnico", "Atención al cliente", "Postventa", "Sales Mexico", "Ventas › Cuentas clave"]) assert.ok(isSalesDept(n), n);
  for (const n of ["Finanzas", "Legal", "Recursos Humanos", "General", "Contabilidad", "", undefined]) assert.ok(!isSalesDept(n), String(n));
});

test("members do not see the compensation matrix; leaders see everything", () => {
  assert.equal(visibleSections(true).length, SALES_SECTIONS.length);
  assert.ok(!visibleSections(false).includes("matrix"));
  assert.equal(resolveSection("matrix", visibleSections(false)), "cases");
  assert.equal(resolveSection("crm", visibleSections(false)), "crm");
  assert.equal(resolveSection("zzz", visibleSections(true)), "cases");
});

test("clock states: paused and done never alarm, a past due date is breached, under two hours warns", () => {
  assert.equal(clockState(clock({ paused: true, due: "2020-01-01T00:00:00Z" }), NOW), "paused");
  assert.equal(clockState(clock({ done_at: "2026-12-14T10:00:00Z" }), NOW), "done");
  assert.equal(clockState(clock({ due: "2026-12-14T14:00:00Z" }), NOW), "breached");
  assert.equal(clockState(clock({ due: "2026-12-14T16:30:00Z" }), NOW), "warning");
  assert.equal(clockState(clock({ due: "2026-12-15T16:30:00Z" }), NOW), "ok");
  assert.equal(clockState(clock({ due: "0001-01-01T00:00:00Z" }), NOW), "none");
  assert.equal(clockState(undefined, NOW), "none");
});

test("remaining time reads in days, hours or minutes, and says when it is late", () => {
  assert.deepEqual(remainingParts(clock({ due: "2026-12-16T18:00:00Z" }), NOW), { n: 2, unit: "d", late: false });
  assert.deepEqual(remainingParts(clock({ due: "2026-12-14T20:10:00Z" }), NOW), { n: 5, unit: "h", late: false });
  assert.deepEqual(remainingParts(clock({ due: "2026-12-14T14:20:00Z" }), NOW), { n: 40, unit: "min", late: true });
});

test("the inbox puts «hablar con una persona» first, then breached, closed last", () => {
  const rows = [
    kase("solved", { status: "solved", needs_person: true }),
    kase("late", { resolution: clock({ due: "2026-12-14T09:00:00Z" }) }),
    kase("calm"),
    kase("person", { needs_person: true, status: "person", priority: "low" }),
  ];
  assert.deepEqual(inboxOrder(rows, NOW).map((c) => c.id), ["person", "late", "calm", "solved"]);
});

test("a batch only offers the changes of the records the person owns", () => {
  const ch = (id, owner, status = "proposed") => ({ id, owner_id: owner, status, profile: "hubspot", object: "opportunity", record_id: id, record_name: id, field: "stage", old_value: "", new_value: "", reason: "", source: "hygiene", proposed_at: "" });
  const all = [ch("1", "ana"), ch("2", "luis"), ch("3", "ana", "applied"), ch("4", "ana")];
  assert.deepEqual(batchable(all, "ana").map((c) => c.id), ["1", "4"]);
  assert.deepEqual(batchable(all, "").map((c) => c.id), []);
  assert.deepEqual(batchable(all, "marta"), []);
  assert.deepEqual(byOwner(all).map((g) => [g.owner, g.items.length]), [["ana", 2], ["luis", 1]]);
});

test("compensation rule form: amounts validated, unedited parts kept, empty means any", () => {
  const base = { reason: "defect", auto_up_to: 500, approver: { kind: "dept_lead" }, deadline_hours: 8 };
  const d = compToDraft(base);
  assert.deepEqual(d, { reason: "defect", tier: "", auto: "500", direction: "" });
  const ok = draftToComp({ ...d, auto: "750,5", direction: "5000", tier: "oro" }, base);
  assert.equal(ok.rule.auto_up_to, 750.5);
  assert.equal(ok.rule.direction_above, 5000);
  assert.equal(ok.rule.customer_tier, "oro");
  assert.deepEqual(ok.rule.approver, { kind: "dept_lead" });
  assert.equal(draftToComp({ ...d, reason: "" }, base).rule.reason, undefined);
  assert.equal(draftToComp({ ...d, auto: "-1" }).err, "sv.matrix.err.auto");
  assert.equal(draftToComp({ ...d, auto: "abc" }).err, "sv.matrix.err.auto");
  assert.equal(draftToComp({ ...d, auto: "500", direction: "100" }).err, "sv.matrix.err.direction");
});
