// Run: node --test src/lib/departmentHomeLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEPT_TABS, resolveDeptTab, visibleTabs, tabOrSummary, canSeeDepartmentHome, managedOffices, branchRoots, defaultOffice, chainTo, branchOf, childrenOf,
  treeRows, awaitingOf, reviewedOnTimePct, requestsThisWeek, budgetFigure, workingNow, inBranch, peopleOf, filterActivity, byDay, activityCsv, NO_FILTER, activityStatus, agentTookPart,
} from "./departmentHomeLogic.ts";

const o = (id, parent, extra = {}) => ({ id, name: id[0].toUpperCase() + id.slice(1), general: id === "general", parent_id: parent, can_manage: true, can_enter: true, member_count: 3, agents: ["a"], ...extra });
const OFFICES = [o("general", ""), o("comercial", "general"), o("ventas", "comercial"), o("postventa", "ventas"), o("legal", "general")];

test("ten tabs; Spanish names and aliases resolve, unknown opens the summary", () => {
  assert.equal(DEPT_TABS.length, 11);
  assert.equal(resolveDeptTab("calendario"), "calendar");
  assert.equal(resolveDeptTab("trabajo"), "work");
  assert.equal(resolveDeptTab("personas"), "people");
  assert.equal(resolveDeptTab("Reglas"), "rules");
  assert.equal(resolveDeptTab("subdepartamentos"), "subs");
  assert.equal(resolveDeptTab("activity"), "activity");
  assert.equal(resolveDeptTab("zzz"), "summary");
  assert.equal(resolveDeptTab(null), "summary");
});

test("a leader sees every tab; somebody who only enters does not get rules, budget or subdepartments", () => {
  assert.equal(visibleTabs({ can_manage: true }, { admin: false }).length, 11);
  assert.equal(visibleTabs({ can_manage: false }, { admin: true }).length, 11);
  const v = visibleTabs({ can_manage: false }, { admin: false });
  assert.deepEqual(v, ["summary", "work", "people", "agents", "folders", "activity"]);
  assert.equal(visibleTabs({ can_manage: true, general: true }, { admin: false }).includes("start"), false); // General has no first week
  // a champion who does not manage the department: only their own screen; a champion who manages it keeps every tab
  assert.deepEqual(visibleTabs({ can_manage: false, champion: true }, { admin: false }), ["start"]);
  assert.equal(visibleTabs({ can_manage: true, champion: true }, { admin: false }).length, 11);
  assert.deepEqual(visibleTabs({ can_manage: false, champion: true, general: true }, { admin: false }), ["summary", "work", "people", "agents", "folders", "activity"]); // never General
  assert.equal(tabOrSummary("rules", v), "summary");
  assert.equal(tabOrSummary("people", v), "people");
});

test("only leaders and the direction see the page", () => {
  assert.equal(canSeeDepartmentHome([o("ventas", "x", { can_manage: false })], { admin: false }), false);
  assert.equal(canSeeDepartmentHome([o("ventas", "x")], { admin: false }), true);
  assert.equal(canSeeDepartmentHome([], { admin: true }), true);
  assert.equal(canSeeDepartmentHome([o("ventas", "x", { can_enter: false })], { admin: false }), false);
});

test("branch roots: a leader of two branches has two; of a branch and its child, one; the direction opens General", () => {
  const two = managedOffices(OFFICES.filter((x) => ["ventas", "legal"].includes(x.id)), { admin: false });
  assert.deepEqual(branchRoots(two).map((x) => x.id), ["legal", "ventas"]);
  const nested = managedOffices(OFFICES.filter((x) => ["ventas", "postventa"].includes(x.id)), { admin: false });
  assert.deepEqual(branchRoots(nested).map((x) => x.id), ["ventas"]);
  assert.equal(defaultOffice(managedOffices(OFFICES, { admin: true }))?.id, "general");
  assert.equal(defaultOffice([]), undefined);
  // an office the person cannot manage is left out unless they are the direction
  const mixed = [o("ventas", "x"), o("legal", "x", { can_manage: false })];
  assert.deepEqual(managedOffices(mixed, { admin: false }).map((x) => x.id), ["ventas"]);
  assert.equal(managedOffices(mixed, { admin: true }).length, 2);
});

test("path and branch of a department", () => {
  assert.deepEqual(chainTo(OFFICES, "postventa").map((x) => x.id), ["general", "comercial", "ventas", "postventa"]);
  assert.deepEqual(branchOf(OFFICES, "comercial").map((x) => x.id), ["comercial", "ventas", "postventa"]);
  assert.deepEqual(childrenOf(OFFICES, "general").map((x) => x.id), ["comercial", "legal"]);
  assert.deepEqual(chainTo(OFFICES, "nope"), []);
  // a loop in the data is cut, not followed
  const loop = [o("a", "b"), o("b", "a")];
  assert.equal(chainTo(loop, "a").length, 2);
  assert.equal(branchOf(loop, "a").length, 2);
});

test("tree rows hang the branch from its root", () => {
  const rows = treeRows(branchOf(OFFICES, "comercial"), "comercial");
  const by = Object.fromEntries(rows.map((r) => [r.id, r]));
  assert.equal(by.comercial.parent_id, "");
  assert.equal(by.ventas.parent_id, "comercial");
  assert.deepEqual(by.comercial.children, ["ventas"]);
  assert.equal(by.ventas.people, 3);
});

test("what waits for the leader: the branch only, oldest first, no office is General", () => {
  const items = [
    { id: "1", office_id: "ventas", created_at: "2026-12-10T10:00:00Z", status: "pending" },
    { id: "2", office_id: "legal", created_at: "2026-12-09T10:00:00Z", status: "pending" },
    { id: "3", created_at: "2026-12-08T10:00:00Z" },
    { id: "4", office_id: "ventas", created_at: "2026-12-07T10:00:00Z", status: "approved" },
    { id: "5", office_id: "postventa", created_at: "2026-12-06T10:00:00Z", status: "pending" },
  ];
  assert.deepEqual(awaitingOf(items, new Set(["ventas", "postventa"])).map((x) => x.id), ["5", "1"]);
  assert.deepEqual(awaitingOf(items, new Set(["general"])).map((x) => x.id), ["3"]);
});

test("figures", () => {
  const now = Date.parse("2026-12-13T12:00:00Z");
  assert.equal(reviewedOnTimePct([], now), 100);
  assert.equal(reviewedOnTimePct([{ created_at: "2026-12-13T08:00:00Z" }, { created_at: "2026-12-11T08:00:00Z" }], now), 50);
  assert.equal(requestsThisWeek([{ created_at: "2026-12-12T00:00:00Z" }, { created_at: "2026-12-01T00:00:00Z" }, { created_at: "bad" }], now), 1);
  assert.equal(budgetFigure({ limit_usd: 100, used_pct: 42.4, status: "ok" }), 42);
  assert.equal(budgetFigure({ limit_usd: 0, used_pct: 0, status: "no_limit" }), null);
  assert.equal(budgetFigure(undefined), null);
  assert.equal(workingNow(["a", "b", "c"], { a: "working", b: "idle", c: "thinking" }), 2);
});

const ROWS = [
  { request_id: "r1", title: "Contrato Acme", status: "done", office_name: "Ventas", asked_by: "Marta", created_at: "2026-12-12T15:00:00" },
  { request_id: "r2", title: "Informe de cierre", status: "done", office_name: "Legal", asked_by: "Rodrigo", created_at: "2026-12-10T09:00:00" },
  { request_id: "r3", title: "Oferta Zeta", status: "running", office_name: "Ventas", asked_by: "Marta", created_at: "2026-12-12T09:00:00" },
];

test("activity: state words and who took part", () => {
  assert.equal(activityStatus("done"), "done");
  assert.equal(activityStatus("awaiting_approval"), "waiting");
  assert.equal(activityStatus("planning"), "running");
  assert.equal(activityStatus("cancelled"), "cancelled");
  const tr = { steps: [{ agent: "Elena" }, { agent: "Sofía", from_agent: "Marco" }], deliverable: { agent: "Sofía" } };
  assert.equal(agentTookPart(tr, "elena"), true);
  assert.equal(agentTookPart(tr, "Marco"), true);
  assert.equal(agentTookPart(tr, "Zoe"), false);
  assert.equal(agentTookPart(tr, ""), false);
});

test("activity: branch, people, filters, days and export", () => {
  assert.equal(inBranch(ROWS.map((r) => ({ ...r, office_id: r.office_name.toLowerCase() })), new Set(["ventas"])).length, 2);
  assert.equal(inBranch([{ office_id: "" }, { office_id: "legal" }], new Set(["general"])).length, 1);
  assert.equal(inBranch(ROWS, new Set()).length, 3);
  assert.deepEqual(peopleOf(ROWS), ["Marta", "Rodrigo"]);
  assert.deepEqual(filterActivity(ROWS, NO_FILTER).map((r) => r.request_id), ["r1", "r3", "r2"]);
  assert.deepEqual(filterActivity(ROWS, { ...NO_FILTER, person: "Rodrigo" }).map((r) => r.request_id), ["r2"]);
  assert.deepEqual(filterActivity(ROWS, { ...NO_FILTER, from: "2026-12-11", to: "2026-12-12" }).map((r) => r.request_id), ["r1", "r3"]);
  assert.deepEqual(filterActivity(ROWS, { ...NO_FILTER, text: "oferta" }).map((r) => r.request_id), ["r3"]);
  assert.deepEqual(filterActivity(ROWS, { ...NO_FILTER, agent: "x" }, new Set(["r2"])).map((r) => r.request_id), ["r2"]);
  assert.equal(filterActivity(ROWS, { ...NO_FILTER, agent: "x" }, null).length, 3); // not known yet: nothing is hidden
  assert.deepEqual(byDay(ROWS).map((g) => [g.day, g.rows.length]), [["2026-12-12", 2], ["2026-12-10", 1]]);
  const csv = activityCsv([{ ...ROWS[0], title: '=HYPERLINK("x"), "q"' }], ["Fecha", "Pedido", "Quién", "Departamento", "Estado"]);
  assert.match(csv.split("\n")[1], /^2026-12-12T15:00:00,"'=HYPERLINK\(""x""\), ""q"""/);
});
