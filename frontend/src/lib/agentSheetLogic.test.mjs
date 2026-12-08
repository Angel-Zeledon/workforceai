// Run: node --test src/lib/agentSheetLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { SHEET_TABS, GROUP_SETTINGS, resolveSheetTab, originOf, spendCapAllowed, parseCapInput } from "./agentSheetLogic.ts";

test("seven groups; each name and alias lands in one, the old four tabs included", () => {
  assert.deepEqual([...SHEET_TABS], ["identity", "where", "knows", "decides", "intake", "responsible", "history", "lifecycle"]);
  for (const k of SHEET_TABS) assert.equal(resolveSheetTab(k), k);
  assert.equal(resolveSheetTab("who"), "identity");
  assert.equal(resolveSheetTab("Puesto"), "where");
  assert.equal(resolveSheetTab("perms"), "decides");
  assert.equal(resolveSheetTab("permissions"), "decides");
  assert.equal(resolveSheetTab("skills"), "knows");
  assert.equal(resolveSheetTab("habilidades"), "knows");
  assert.equal(resolveSheetTab("folders"), "knows");
  assert.equal(resolveSheetTab("presupuesto-no-existe"), "identity");
  assert.equal(resolveSheetTab(null), "identity");
});

test("every setting of the endpoint is shown in exactly one group", () => {
  const all = Object.values(GROUP_SETTINGS).flat();
  assert.equal(new Set(all).size, all.length);
  for (const k of ["instructions", "tone", "autonomy_level", "spend_cap", "skills", "folders", "connections", "position", "offices", "responsible"]) assert.ok(all.includes(k), k);
});

test("origin label: inherited from a named origin, or the agent's own", () => {
  const inh = originOf({ source: "puesto", source_name: "Analista de pagos II", inherited: true, editable_by_you: true });
  assert.equal(inh.kind, "inherited");
  assert.equal(inh.sourceKey, "agentcfg.src.puesto");
  assert.deepEqual(inh.sourceParams, { name: "Analista de pagos II" });
  assert.equal(inh.canChange, true);
  const company = originOf({ source: "empresa", inherited: true, editable_by_you: false });
  assert.equal(company.sourceKey, "agentcfg.src.empresa");
  assert.equal(company.canChange, false);
  const nameless = originOf({ source: "departamento", inherited: true, editable_by_you: true });
  assert.equal(nameless.sourceKey, "agentcfg.src.departamento.plain");
  const own = originOf({ source: "agente", inherited: false, editable_by_you: true });
  assert.equal(own.kind, "own");
  assert.equal(originOf({ source: "inventado", inherited: true, editable_by_you: false }).sourceKey, "agentcfg.src.empresa");
});

test("lower only is only offered to someone who can change the setting", () => {
  assert.equal(originOf({ source: "agente", inherited: false, editable_by_you: true, lower_only: true }).lowerOnly, true);
  assert.equal(originOf({ source: "agente", inherited: false, editable_by_you: false, lower_only: true }).lowerOnly, false);
});

test("a leader can only lower the spend cap; the direction can do anything valid", () => {
  assert.deepEqual(spendCapAllowed(25, 10, true), { ok: true });
  assert.deepEqual(spendCapAllowed(25, 25, true), { ok: true });
  assert.deepEqual(spendCapAllowed(25, 50, true), { ok: false, reason: "raise" });
  assert.deepEqual(spendCapAllowed(25, 0, true), { ok: false, reason: "raise" }); // removing the cap raises it
  assert.deepEqual(spendCapAllowed(0, 40, true), { ok: true }); // from no cap any cap lowers it
  assert.deepEqual(spendCapAllowed(25, 50, false), { ok: true });
  assert.deepEqual(spendCapAllowed(25, 0, false), { ok: true });
  assert.equal(spendCapAllowed(25, NaN, false).ok, false);
  assert.equal(spendCapAllowed(25, -1, false).ok, false);
  assert.equal(spendCapAllowed(25, 2_000_000, false).ok, false);
});

test("what is typed in the cap box", () => {
  assert.equal(parseCapInput(""), 0);
  assert.equal(parseCapInput(" 25 "), 25);
  assert.equal(parseCapInput("25,5"), 25.5);
  assert.ok(Number.isNaN(parseCapInput("abc")));
  assert.ok(Number.isNaN(parseCapInput("1.234")));
});
