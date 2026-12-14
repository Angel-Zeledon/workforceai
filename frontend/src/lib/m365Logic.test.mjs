// Unit tests of the Microsoft 365 card (Ajustes) and of the add-in core (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import { canDownload, cleanOffices, diffInput, isTenantId, needsProof, proofResultKey, setupSteps, toggleOffice, m365ErrorKey } from "./m365Logic.ts";
import { addinErrorKey, askBody, pickLayout, rangeToCsv, safeTraceUrl, sheetPlan, slidesPlan, ssoNeedsFallback, taskOf, tasksFor, uniqueSheetName, validate, waitForAnswer } from "./officeAddin/core.ts";

const view = { bot_configured: true, addin_configured: false, messages_url: "", app_url: "", bound: true, verified: true, proof_available: true, tenant_id: "11111111-2222-3333-4444-555555555555", enabled: true, offices: [], locale: "es", high_risk_in_app: true, accounts_available: true };

test("tenant ids are GUIDs", () => {
  assert.ok(isTenantId(" 11111111-2222-3333-4444-555555555555 "));
  assert.ok(!isTenantId("contoso.onmicrosoft.com"));
  assert.ok(!isTenantId(""));
});
test("setup steps say who does each one", () => {
  const s = setupSteps(view);
  assert.deepEqual(s.map((x) => [x.id, x.state, x.owner]), [["bot", "ok", true], ["addin", "todo", true], ["tenant", "ok", false]]);
});
test("a claim without proof is pending: not connected, no packages", () => {
  const pending = { ...view, verified: false };
  assert.ok(needsProof(pending));
  assert.ok(!needsProof(view));
  assert.ok(!canDownload(pending));
  assert.ok(canDownload(view));
  assert.equal(setupSteps(pending).find((x) => x.id === "tenant").state, "todo");
});
test("the result of the proof is a plain message, never the raw value", () => {
  assert.equal(proofResultKey("ok"), "m365.proof.ok");
  assert.equal(proofResultKey("not_admin"), "m365.proof.notAdmin");
  assert.equal(proofResultKey("wrong_tenant"), "m365.proof.wrongTenant");
  assert.equal(proofResultKey("taken"), "m365.err.taken");
  assert.equal(proofResultKey("<script>"), "m365.proof.failed");
  assert.equal(proofResultKey(null), null);
});
test("departments: unknown ids dropped, toggling", () => {
  assert.deepEqual(cleanOffices(["b", "x", "a", "b"], ["a", "b"]), ["a", "b"]);
  assert.deepEqual(toggleOffice(["a"], "b"), ["a", "b"]);
  assert.deepEqual(toggleOffice(["a", "b"], "a"), ["b"]);
});
test("only what changed is sent", () => {
  const same = { tenant: view.tenant_id, enabled: true, allOffices: true, offices: [], locale: "es", highRisk: true };
  assert.deepEqual(diffInput(view, same), {});
  assert.deepEqual(diffInput(view, { ...same, enabled: false, offices: ["a"], allOffices: false }), { enabled: false, offices: ["a"] });
  assert.equal(diffInput(null, same).tenant_id, view.tenant_id);
});
test("errors map to plain messages", () => {
  assert.equal(m365ErrorKey(409), "m365.err.taken");
  assert.equal(m365ErrorKey(400), "m365.err.tenant");
  assert.equal(m365ErrorKey(500), "m365.err.save");
  assert.equal(addinErrorKey(403, "m365_other_company"), "m365.err.otherCompany");
  assert.equal(addinErrorKey(500), "m365.err.generic");
});

test("every host has tasks and none can send", () => {
  for (const h of ["word", "excel", "powerpoint", "outlook"]) {
    assert.ok(tasksFor(h).length > 0);
    for (const t of tasksFor(h)) assert.ok(!t.actions.some((a) => /send/i.test(a)), t.id);
  }
});
test("validation: selection needed, instruction needed", () => {
  assert.equal(validate(taskOf("word", "rewrite"), "", "").ok, false);
  assert.equal(validate(taskOf("word", "rewrite"), "", "texto").ok, true);
  assert.equal(validate(taskOf("powerpoint", "slides"), "", "").ok, false);
  assert.equal(validate(taskOf("word", "ask"), "", "x").ok, false);
  assert.equal(validate(taskOf("excel", "analyze"), "", "x".repeat(100001)).ok, false);
});
test("request body names host and task only", () => {
  assert.deepEqual(askBody(taskOf("excel", "explain"), " hola ", "a,b"), { host: "excel", task: "explain", text: "hola", selection: "a,b" });
});
test("sheet plan pads rows and names sheets safely", () => {
  const p = sheetPlan({ status: "answered", sources: [], structured: { title: "T", cells: [["a", "b"], ["=SUM(A1)"]] } });
  assert.equal(p.cols, 2);
  assert.deepEqual(p.values[1], ["=SUM(A1)", ""]);
  assert.equal(sheetPlan({ status: "answered", sources: [] }), null);
  assert.equal(uniqueSheetName("a/b:c", ["Other"]), "a b c");
  assert.equal(uniqueSheetName("X", ["x"]), "X (2)");
  assert.ok(uniqueSheetName("y".repeat(60), []).length <= 31);
});
test("csv quotes", () => {
  assert.equal(rangeToCsv([["a,b", 'c"d'], [1, null]]).csv, '"a,b","c""d"\n1,\n');
  assert.ok(rangeToCsv([["aaaa"], ["bbbb"]], 6).truncated);
});
test("slides and layout", () => {
  const p = slidesPlan({ status: "answered", sources: [], structured: { slides: [{ title: "A", bullets: ["x", "y"], notes: "n" }] } });
  assert.equal(p.slides[0].body, "x\ny");
  assert.equal(pickLayout([{ id: "1", name: "Title" }, { id: "2", name: "Title and Content" }]), "2");
  assert.equal(pickLayout([]), null);
});
test("trace link stays on our own origin", () => {
  assert.equal(safeTraceUrl("https://evil.example/x", "https://app.example"), null);
  assert.ok(safeTraceUrl("https://app.example/t/1", "https://app.example"));
  assert.equal(safeTraceUrl("javascript:alert(1)", "https://app.example"), null);
});
test("polling stops when answered or out of time", async () => {
  let t = 0, n = 0;
  const a = await waitForAnswer({ first: { status: "accepted", sources: [] }, fetchOnce: async () => (++n < 3 ? { status: "accepted", sources: [] } : { status: "answered", sources: [] }), sleep: async (ms) => { t += ms; }, now: () => t });
  assert.equal(a.status, "answered");
  const b = await waitForAnswer({ first: { status: "accepted", sources: [] }, fetchOnce: async () => ({ status: "accepted", sources: [] }), sleep: async (ms) => { t += ms; }, now: () => t, maxMs: 10_000 });
  assert.equal(b.status, "accepted");
});
test("sso fallback codes", () => {
  assert.ok(ssoNeedsFallback(13007));
  assert.ok(!ssoNeedsFallback(99999));
});

test("the add-in sources contain no send call (Outlook never sends by itself)", () => {
  for (const f of ["officeAddin/hosts.ts", "officeAddin/client.ts", "officeAddin/core.ts", "../components/officeAddin/AddinApp.tsx"]) {
    const src = readFileSync(new URL(f, import.meta.url), "utf8").split("\n").filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l)).join("\n");
    assert.ok(!/\.send\w*\(|sendMail|\/send\b/i.test(src), f);
  }
});
