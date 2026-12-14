import assert from "node:assert/strict";
import { test } from "node:test";
import { showArea } from "./functionsLogic.ts";
import { NAV_AREA_FUNCTIONS, navPlan, moreTools, convGroup, groupConversations, greetingPart, departmentPath, firstName, isDirection, isLeader } from "./navLogic.ts";

const base = { level: "person", leadsOffice: false, held: [], isAdmin: false, preferFull: false, pending: 0 };

test("an employee sees the minimum: new chat, files, and Te necesitan only when something waits", () => {
  const p = navPlan(base);
  assert.equal(p.needsYou, false); assert.equal(p.department, false); assert.equal(p.company, false);
  assert.deepEqual(p.more, []);
  assert.equal(navPlan({ ...base, pending: 2 }).needsYou, true);
});

test("an employee who turned on the full app only gets the basic tools, never people/agents/offices", () => {
  const more = moreTools({ ...base, preferFull: true });
  assert.ok(more.includes("chats") && more.includes("projects"));
  for (const x of ["people", "agents", "offices", "skills", "catalog", "connections", "customers"]) assert.ok(!more.includes(x), x);
});

test("a leader gets Mi departamento and more tools, but not Empresa", () => {
  const i = { ...base, level: "department", leadsOffice: true };
  const p = navPlan(i);
  assert.equal(p.department, true); assert.equal(p.company, false); assert.equal(p.needsYou, true);
  assert.ok(p.more.includes("people") && p.more.includes("agents") && p.more.includes("skills") && p.more.includes("catalog"));
  assert.ok(!p.more.includes("connections"));
});

test("direction by function: business sees offices and customers, finance and compliance do not", () => {
  const business = navPlan({ ...base, held: ["business"] });
  assert.equal(business.company, true); assert.equal(business.department, false);
  assert.ok(business.more.includes("offices") && business.more.includes("customers"));
  const finance = navPlan({ ...base, held: ["finance"] });
  assert.equal(finance.company, true);
  assert.ok(!finance.more.includes("customers") && !finance.more.includes("connections"));
  const platform = navPlan({ ...base, held: ["platform"] });
  assert.ok(platform.more.includes("connections") && platform.more.includes("catalog"));
});

test("an admin or owner sees everything; unknown functions do not open Empresa on their own", () => {
  const admin = navPlan({ ...base, isAdmin: true, held: null });
  assert.equal(admin.company, true);
  assert.ok(admin.more.includes("connections") && admin.more.includes("offices") && admin.more.includes("customers"));
  assert.equal(isDirection({ level: "person", held: null, isAdmin: false }), false);
  assert.equal(isDirection({ level: "direction", held: null, isAdmin: false }), true);
});

test("a leader who also holds a function sees both entries", () => {
  const p = navPlan({ ...base, leadsOffice: true, held: ["compliance"] });
  assert.equal(p.department, true); assert.equal(p.company, true);
  assert.equal(isLeader({ level: "person", leadsOffice: true }), true);
});

test("conversations group into Hoy / Esta semana / Antes, newest first", () => {
  const now = new Date(2026, 11, 13, 15, 0, 0);
  const d = (days, h = 10) => new Date(2026, 11, 13 - days, h, 0, 0).toISOString();
  assert.equal(convGroup(d(0, 1), now), "today");
  assert.equal(convGroup(d(2), now), "week");
  assert.equal(convGroup(d(6), now), "week");
  assert.equal(convGroup(d(7), now), "before");
  assert.equal(convGroup("nonsense", now), "before");
  const g = groupConversations([{ id: "a", updated_at: d(9) }, { id: "b", updated_at: d(0, 9) }, { id: "c", updated_at: d(0, 12) }], now);
  assert.deepEqual(g.map((x) => x.group), ["today", "before"]);
  assert.deepEqual(g[0].rows.map((r) => r.id), ["c", "b"]);
});

test("greeting follows the hour", () => {
  assert.equal(greetingPart(new Date(2026, 0, 1, 9)), "morning");
  assert.equal(greetingPart(new Date(2026, 0, 1, 15)), "afternoon");
  assert.equal(greetingPart(new Date(2026, 0, 1, 22)), "evening");
});

test("department path takes the deepest office the person belongs to, else the fallback", () => {
  const o = (name, path, depth) => ({ name, path, depth, general: false, is_member: true, is_lead: false });
  assert.equal(departmentPath([o("Ventas", "Ventas", 1), o("Cuentas clave", "Ventas › Cuentas clave", 2)], "General"), "Ventas › Cuentas clave");
  assert.equal(departmentPath([{ name: "General", general: true, is_member: true, is_lead: false }], "General"), "General");
  assert.equal(departmentPath(null, "General"), "General");
});

test("first name", () => {
  assert.equal(firstName("Ana María Pérez"), "Ana");
  assert.equal(firstName("ana@acme.com"), "ana");
  assert.equal(firstName(null), "");
});

test("the menu's copy of the areas agrees with functionsLogic", () => {
  for (const area of Object.keys(NAV_AREA_FUNCTIONS)) {
    for (const f of ["business", "platform", "compliance", "finance"]) {
      assert.equal(NAV_AREA_FUNCTIONS[area].includes(f), showArea([f], area), `${area} / ${f}`);
    }
  }
});
