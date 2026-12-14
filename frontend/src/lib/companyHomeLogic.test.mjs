import test from "node:test";
import assert from "node:assert/strict";
import { showArea } from "./functionsLogic.ts";
import { visibleTabs, resolveTab, resolveSection, legacyTarget, decisionItems, heldFunctions, companyHref, filterByDept, traceHref, COMPANY_TABS, TAB_SECTIONS, TAB_AREA } from "./companyHomeLogic.ts";

const vis = (h) => visibleTabs(h, showArea);

test("each function sees the tabs of its areas (same rules as showArea)", () => {
  assert.deepEqual(vis(["business"]), ["departments", "results", "rollout", "pilots", "budget", "traces", "reviews"]);
  assert.deepEqual(vis(["finance"]), ["pilots", "budget"]);
  assert.deepEqual(vis(["compliance"]), ["traces", "reviews"]);
  assert.deepEqual(vis(["platform"]), ["platform"]);
  assert.deepEqual(vis([]), []);
  assert.deepEqual(vis(["nonsense"]), []);
});

test("the owner (all functions) and an unknown state see every tab", () => {
  assert.deepEqual(vis(["business", "platform", "compliance", "finance"]), [...COMPANY_TABS]);
  assert.deepEqual(vis(null), [...COMPANY_TABS]);
});

test("two functions add their tabs", () => {
  assert.deepEqual(vis(["finance", "compliance"]), ["pilots", "budget", "traces", "reviews"]);
});

test("every tab follows showArea of its area", () => {
  for (const held of [["business"], ["finance"], ["compliance"], ["platform"], []]) {
    for (const t of COMPANY_TABS) assert.equal(vis(held).includes(t), showArea(held, TAB_AREA[t]));
  }
});

test("resolveTab: asked tab, else the first one the person sees, else none", () => {
  assert.equal(resolveTab("trazabilidad", ["compliance"], showArea), "traces");
  assert.equal(resolveTab("trazabilidad", ["business"], showArea), "traces");
  assert.equal(resolveTab("trazabilidad", ["finance"], showArea), "pilots");
  assert.equal(resolveTab(null, ["platform"], showArea), "platform");
  assert.equal(resolveTab("xx", null, showArea), "departments");
  assert.equal(resolveTab("departamentos", [], showArea), null);
});

test("resolveSection", () => {
  assert.equal(resolveSection("departments", "audit"), null);
  assert.equal(resolveSection("traces", "audit"), "audit");
  assert.equal(resolveSection("traces", "bogus"), "sessions");
  assert.equal(resolveSection("platform", null), "identity");
  for (const t of COMPANY_TABS) for (const s of TAB_SECTIONS[t]) assert.equal(resolveSection(t, s), s);
});

test("old addresses land on the matching tab and keep other parameters", () => {
  assert.equal(legacyTarget("direccion", ""), "/empresa?tab=departamentos");
  assert.equal(legacyTarget("direccion", "tab=pilotos&pilot=p1"), "/empresa?tab=pilotos&pilot=p1");
  assert.equal(legacyTarget("direccion", "tab=trazas"), "/empresa?tab=trazabilidad&s=sessions");
  assert.equal(legacyTarget("direccion", "tab=servicio"), "/empresa?tab=seguridad&s=slo");
  assert.equal(legacyTarget("direccion", "tab=imputacion"), "/empresa?tab=presupuesto&s=chargeback");
  assert.equal(legacyTarget("admin", "tab=audit"), "/empresa?tab=trazabilidad&s=audit");
  assert.equal(legacyTarget("admin", "tab=members"), "/empresa?tab=seguridad&s=members");
  assert.equal(legacyTarget("admin", ""), "/empresa?tab=presupuesto&s=spend");
});

test("«Para decidir» keeps what is for the direction", () => {
  const items = [
    { kind: "approval", id: "1", target: "/approvals" },
    { kind: "overage", id: "2", target: "/needs-you", office_name: "Ventas" },
    { kind: "pilot", id: "3", target: "/direccion?tab=pilotos" },
    { kind: "question", id: "4", target: "/chats" },
    { kind: "x", id: "5", target: "/empresa?tab=despliegue" },
  ];
  assert.deepEqual(decisionItems(items).map((i) => i.id), ["2", "3", "5"]);
  assert.equal(decisionItems(items, 1).length, 1);
});

test("trace links and filters", () => {
  assert.equal(traceHref("Ventas"), "/empresa?tab=trazabilidad&s=sessions&dept=Ventas");
  assert.equal(traceHref(), "/empresa?tab=trazabilidad&s=sessions");
  assert.deepEqual(filterByDept([{ office_name: "A" }, { office_name: "B" }], "B"), [{ office_name: "B" }]);
  assert.equal(filterByDept([{ office_name: "A" }], null).length, 1);
  assert.equal(companyHref("pilots"), "/empresa?tab=pilotos");
});

test("heldFunctions orders and drops unknowns", () => {
  assert.deepEqual(heldFunctions(["finance", "x", "business"]), ["business", "finance"]);
  assert.deepEqual(heldFunctions(null), ["business", "platform", "compliance", "finance"]);
});

test("the security tests and the write allowances are reachable from Empresa", () => {
  assert.deepEqual([...TAB_SECTIONS.reviews], ["access", "allowances", "redteam"]);
  assert.ok(TAB_SECTIONS.platform.includes("redteam"));
  assert.equal(resolveSection("reviews", null), "access");
  assert.equal(legacyTarget("admin", "tab=redteam"), "/empresa?tab=seguridad&s=redteam");
  assert.equal(legacyTarget("direccion", "tab=revisiones"), "/empresa?tab=revisiones");
  // Compliance and the business direction (audit) open the reviews; IT (platform) opens the same tests from its tab.
  assert.ok(vis(["compliance"]).includes("reviews"));
  assert.ok(vis(["platform"]).includes("platform"));
});

test("every section of every tab has its name in the three languages", async () => {
  const { readFileSync } = await import("node:fs");
  for (const lang of ["es", "en", "pt"]) {
    const dict = JSON.parse(readFileSync(new URL("./i18n/" + lang + ".json", import.meta.url), "utf8"));
    for (const t of COMPANY_TABS) for (const s of TAB_SECTIONS[t]) assert.ok(dict["co.sec." + s], lang + ": co.sec." + s);
  }
});
