// Interface assistant: the registry covers every main screen and every wired form, the plan executor (with a fake router and
// fake forms) never submits without a yes, and «Deshacer» puts every filled field back (run: npm run test:unit).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { FORMS, ROUTES, TABS, buildRequest, formDecl, routeOfPath, tabPath, targets } from "./uiActions/registry.ts";
import { runPlan, undoJournal, trailText } from "./uiActions/executor.ts";
import { registerForm, resetForms, waitForForm, getForm, visibleFormId } from "./uiActions/liveForms.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(here, "..");
const es = JSON.parse(fs.readFileSync(path.join(here, "i18n", "es.json"), "utf8"));
const t = (k) => es[k] ?? k;

// ---- registry coverage ----

function walk(d, out = []) {
  for (const f of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, f.name);
    if (f.isDirectory()) walk(p, out);
    else if (/\.tsx?$/.test(f.name)) out.push(p);
  }
  return out;
}

const catalogSrc = fs.existsSync(path.resolve(here, "../../../backend/internal/uiassist/catalog.go"))
  ? fs.readFileSync(path.resolve(here, "../../../backend/internal/uiassist/catalog.go"), "utf8") : null;
const serverIds = catalogSrc ? new Set([...catalogSrc.matchAll(/\{ID: "([a-z-]+)", Path: "([^"]+)"/g)].map((m) => m[1])) : null;
const serverPaths = catalogSrc ? Object.fromEntries([...catalogSrc.matchAll(/\{ID: "([a-z-]+)", Path: "([^"]+)"/g)].map((m) => [m[1], m[2]])) : null;

test("every main screen declares at least one navigable target", () => {
  const tg = targets(t);
  for (const r of ROUTES.filter((x) => x.main)) {
    assert.ok(tg.some((x) => x.kind === "route" && x.id === r.id), `${r.id} has no target`);
    assert.ok(t(r.labelKey) && t(r.labelKey) !== r.labelKey, `${r.id}: label key ${r.labelKey} does not exist in es.json`);
  }
  assert.ok(tg.length >= ROUTES.filter((x) => x.main).length + 8, "the main tabs are targets too");
});

test("every app page of the (app) group is reachable through a route of the registry", () => {
  const pagesDir = path.join(SRC, "app", "(app)");
  const pages = walk(pagesDir).filter((f) => /page\.tsx$/.test(f)).map((f) => "/" + path.relative(pagesDir, path.dirname(f)).split(path.sep).filter((x) => !/^\(/.test(x)).join("/"));
  const IGNORED = new Set(["/oauth/consent", "/shop", "/dashboard", "/office", "/org", "/teams", "/admin", "/campo", "/projects/[id]", "/approvals/[id]"]); // not a spoken destination (a consent page, a shop, redirects)
  const known = new Set(ROUTES.map((r) => r.path.replace(/\/\{office\}$/, "")));
  for (const p of pages) {
    if (p === "/" || IGNORED.has(p)) continue;
    const top = "/" + p.split("/")[1];
    const dynamicTail = /\[/.test(p);
    assert.ok(known.has(p) || known.has(top) || [...known].some((k) => k.startsWith(`${p}/`)) || dynamicTail && known.has(top), `the page ${p} is not in the assist registry (add it to ROUTES or to the ignore list with a reason)`);
  }
});

test("every route and tab of the registry exists in the server's catalog, with the same path", { skip: !serverIds }, () => {
  for (const r of ROUTES) {
    assert.ok(serverIds.has(r.id), `route ${r.id} is not in backend/internal/uiassist/catalog.go`);
    assert.equal(serverPaths[r.id], r.path, `route ${r.id}: the server says ${serverPaths[r.id]}`);
  }
  for (const tab of TABS) assert.ok(serverIds.has(tab.route), `tab ${tab.id}: its route ${tab.route} is not in the server's catalog`);
  for (const f of FORMS) assert.ok(serverIds.has(f.route), `form ${f.id}: route ${f.route} is not in the server's catalog`);
});

test("ids are unique and every tab label and alias is well formed", () => {
  const ids = [...ROUTES.map((r) => r.id), ...TABS.map((x) => x.id), ...FORMS.map((f) => f.id)];
  assert.equal(new Set(ids).size, ids.length);
  for (const x of TABS) {
    assert.ok(ROUTES.some((r) => r.id === x.route), `tab ${x.id}: unknown route`);
    assert.ok(es[x.labelKey], `tab ${x.id}: label key ${x.labelKey} is missing`);
    assert.match(x.id, /^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$/);
  }
});

test("every wired form declares fields and actions, and is wired in a component with useAssistForm", () => {
  const sources = walk(path.join(SRC, "components")).map((f) => fs.readFileSync(f, "utf8"));
  for (const f of FORMS) {
    assert.ok(f.dynamic || f.fields.length > 0, `${f.id} declares no fields`);
    assert.ok(f.actions.length > 0, `${f.id} declares no actions`);
    for (const fl of f.fields) assert.ok(es[fl.labelKey], `${f.id}.${fl.name}: label key ${fl.labelKey} is missing`);
    for (const a of f.actions) assert.ok(es[a.labelKey], `${f.id}.${a.id}: label key ${a.labelKey} is missing`);
    assert.ok(es[f.labelKey], `${f.id}: label key ${f.labelKey} is missing`);
    assert.ok(sources.some((s) => s.includes(`useAssistForm("${f.id}"`)), `no component wires the form «${f.id}» with useAssistForm`);
    // a write is never a «read»: the actions that change something say so
    for (const a of f.actions) if (/save|send|add|approve|reject|confirm|use/.test(a.id)) assert.notEqual(a.risk, "read", `${f.id}.${a.id} must not be read-only`);
  }
  assert.ok(FORMS.length >= 8, "the eight main forms are wired");
});

test("the approval form declares a bulk action, and it is the one that is never run", () => {
  const f = FORMS.find((x) => x.id === "approval-decision");
  assert.ok(f.actions.some((a) => a.bulk));
  const decl = formDecl(f, t);
  assert.ok(decl.actions.find((a) => a.id === "approve_all").bulk);
});

test("sensitive fields are marked and never carry their value to the server", () => {
  const entry = { id: "x", route: "settings", labelKey: "nav.settings", fields: [{ name: "pw", labelKey: "nav.settings", type: "text", sensitive: true }, { name: "n", labelKey: "nav.settings", type: "text" }], actions: [{ id: "a", labelKey: "nav.settings", risk: "write" }] };
  const d = formDecl(entry, t, { values: { pw: "hunter2", n: "visible" } });
  assert.equal(d.fields[0].sensitive, true);
  assert.equal(d.fields[0].value, undefined);
  assert.equal(d.fields[1].value, "visible");
});

test("routeOfPath understands the paths of the app", () => {
  assert.equal(routeOfPath("/departamento"), "mydept");
  assert.equal(routeOfPath("/departamento/ventas"), "mydept");
  assert.equal(routeOfPath("/approvals/inbox"), "approvals");
  assert.equal(routeOfPath("/approvals/abc"), "approvals");
  assert.equal(routeOfPath("/asistente"), "assistant");
  assert.equal(routeOfPath("/"), "office");
  assert.equal(routeOfPath("/settings"), "settings");
  assert.equal(routeOfPath("/d/ventas/puestos"), "dept-files");
});

test("tab URLs follow the param each screen uses", () => {
  assert.equal(tabPath("mydept", "budget"), "/departamento?tab=budget");
  assert.equal(tabPath("settings", "members"), "/settings?s=members");
  assert.equal(tabPath("mydept", "nope"), "");
});

test("the request carries the menu, the forms, the live values and where the person is", () => {
  resetForms();
  registerForm("invite-person", { values: () => ({ email: "a@b.co", role: "member" }), set: () => true, run: () => {}, locked: () => ["role"] });
  const live = { get: getForm, visible: visibleFormId };
  const r = buildRequest("ve a presupuesto", "voice", t, "es", { pathname: "/departamento", search: "?tab=summary" }, live, { selection: "texto" });
  assert.equal(r.route, "mydept");
  assert.equal(r.tab, "summary");
  assert.equal(r.visible_form, "invite-person");
  assert.equal(r.via, "voice");
  const inv = r.forms.find((f) => f.id === "invite-person");
  assert.equal(inv.fields.find((f) => f.name === "email").value, "a@b.co");
  assert.equal(inv.fields.find((f) => f.name === "role").readonly, true);
  assert.ok(r.targets.some((x) => x.id === "mydept.budget" && x.aliases.includes("límites")));
  assert.equal(r.selection, "texto");
  resetForms();
});

// ---- executor ----

function harness({ forms = {}, confirmWith = true } = {}) {
  const log = { go: [], said: [], trails: [], events: [], confirmed: [], ran: [], highlights: [] };
  const handles = {};
  for (const [id, init] of Object.entries(forms)) {
    const values = { ...init.values };
    handles[id] = {
      values: () => ({ ...values }),
      set: (n, v) => { if (!(n in values) || init.locked?.includes(n)) return false; values[n] = v; return true; },
      run: (a) => { log.ran.push(`${id}/${a}`); },
    };
  }
  const deps = {
    go: (p) => log.go.push(p),
    tabPath,
    currentRoute: () => "assistant",
    form: async (id) => handles[id] ?? null,
    confirm: async (s, label) => { log.confirmed.push(`${s.form}/${s.action}:${label}`); return confirmWith; },
    say: (x) => log.said.push(x),
    trail: (l) => log.trails.push(trailText(l)),
    event: (k, d) => log.events.push([k, d]),
    highlight: (f, n) => log.highlights.push([f, n]),
  };
  return { deps, log, handles };
}
const plan = (steps) => ({ intent: "ui", source: "rules", steps });

test("multi-page navigation goes in one hop, with the trail «Mi departamento › Presupuesto › Límites»", async () => {
  const { deps, log } = harness();
  const r = await runPlan(plan([
    { kind: "navigate", target: "mydept", path: "/departamento", label: "Mi departamento" },
    { kind: "openTab", target: "mydept.budget", tab: "budget", label: "Presupuesto" },
  ]), deps);
  assert.ok(r.ok);
  assert.deepEqual(log.go, ["/departamento?tab=budget"], "one router push for the whole chain");
  assert.deepEqual(log.trails, ["Mi departamento", "Mi departamento › Presupuesto"]);
});

test("a plan across two screens pushes the first and the last only when something is in between", async () => {
  const { deps, log } = harness({ forms: { "supplier-file": { values: { name: "" } } } });
  const r = await runPlan(plan([
    { kind: "navigate", target: "office", path: "/", label: "Oficina" },
    { kind: "navigate", target: "mydept", path: "/departamento", label: "Mi departamento" },
    { kind: "openTab", target: "mydept.purchases", tab: "purchases", label: "Compras" },
    { kind: "fill", form: "supplier-file", field: "name", value: "Acme" },
  ]), deps);
  assert.ok(r.ok);
  assert.deepEqual(log.go, ["/", "/departamento?tab=purchases"]);
});

test("fills are previews: highlighted, journaled, and «Deshacer» puts every field back", async () => {
  const { deps, log, handles } = harness({ forms: { limits: { values: { a: "1", b: "", c: "x" } } } });
  const r = await runPlan(plan([
    { kind: "fill", form: "limits", field: "a", value: "300" },
    { kind: "fill", form: "limits", field: "b", value: "300" },
    { kind: "fill", form: "limits", field: "c", value: "300" },
    { kind: "fill", form: "limits", field: "a", value: "999" }, // the same field twice
  ]), deps);
  assert.ok(r.ok);
  assert.deepEqual(handles.limits.values(), { a: "999", b: "300", c: "300" });
  assert.deepEqual(log.highlights.at(-1), ["limits", ["a", "b", "c", "a"]]);
  assert.deepEqual(log.ran, [], "filling submits nothing");
  const n = undoJournal(r.journal, (id) => handles[id]);
  assert.equal(n, 4);
  assert.deepEqual(handles.limits.values(), { a: "1", b: "", c: "x" }, "back to the start, even the field filled twice");
});

test("askConfirm runs the action only when the person says yes", async () => {
  const yes = harness({ forms: { limits: { values: { a: "" } } }, confirmWith: true });
  const steps = [{ kind: "fill", form: "limits", field: "a", value: "5" }, { kind: "askConfirm", form: "limits", action: "save", label: "Guardar", risk: "write", text: "Voy a guardar" }];
  const r1 = await runPlan(plan(steps), yes.deps);
  assert.deepEqual(yes.log.ran, ["limits/save"]);
  assert.deepEqual(r1.ran, { form: "limits", action: "save" });
  assert.ok(yes.log.events.some(([k]) => k === "confirmed"));

  const no = harness({ forms: { limits: { values: { a: "" } } }, confirmWith: false });
  const r2 = await runPlan(plan(steps), no.deps);
  assert.deepEqual(no.log.ran, [], "a no runs nothing");
  assert.equal(r2.declined, true);
  assert.ok(no.log.events.some(([k]) => k === "declined"));
  assert.equal(no.handles.limits.values().a, "5", "the preview stays so the person can undo it");
});

test("an act step that is not read-only never runs", async () => {
  const { deps, log } = harness({ forms: { limits: { values: {} } } });
  const r = await runPlan(plan([{ kind: "act", form: "limits", action: "save", risk: "write" }]), deps);
  assert.equal(r.ok, false);
  assert.deepEqual(log.ran, []);
  const ok = await runPlan(plan([{ kind: "act", form: "limits", action: "preview", risk: "read" }]), harness({ forms: { limits: { values: {} } } }).deps);
  assert.ok(ok.ok);
});

test("a form that never appears, or a field that does not exist, stops the plan with a plain problem", async () => {
  const none = await runPlan(plan([{ kind: "fill", form: "ghost", field: "a", value: "1" }]), harness().deps);
  assert.equal(none.ok, false);
  assert.equal(none.problem, "noForm");
  const nofield = await runPlan(plan([{ kind: "fill", form: "limits", field: "hidden_field", value: "1" }]), harness({ forms: { limits: { values: { a: "" } } } }).deps);
  assert.equal(nofield.problem, "noField");
  const locked = await runPlan(plan([{ kind: "fill", form: "limits", field: "a", value: "1" }]), harness({ forms: { limits: { values: { a: "" }, locked: ["a"] } } }).deps);
  assert.equal(locked.problem, "noField", "a disabled field is not filled");
  const badTab = await runPlan(plan([{ kind: "openTab", target: "x", tab: "nope" }]), harness().deps);
  assert.equal(badTab.problem, "noTab");
});

test("an unknown step kind (submit, click, approve) stops the plan before it touches anything", async () => {
  for (const kind of ["submit", "click", "approve"]) {
    const { deps, log, handles } = harness({ forms: { limits: { values: { a: "" } } } });
    const r = await runPlan(plan([{ kind, form: "limits", action: "save" }]), deps);
    assert.equal(r.ok, false);
    assert.deepEqual(log.ran, []);
    assert.equal(handles.limits.values().a, "");
  }
});

test("answers are said; a navigate step without a path from the server does nothing", async () => {
  const { deps, log } = harness();
  await runPlan(plan([{ kind: "answer", text: "No puedo aprobar todo." }]), deps);
  assert.deepEqual(log.said, ["No puedo aprobar todo."]);
  const bad = await runPlan(plan([{ kind: "navigate", target: "mydept" }]), deps);
  assert.equal(bad.ok, false);
  assert.deepEqual(log.go, []);
});

test("waitForForm resolves when the form mounts, or false when it never does", async () => {
  resetForms();
  const w = waitForForm("late", 500);
  setTimeout(() => registerForm("late", { values: () => ({}), set: () => true, run: () => {} }), 20);
  assert.equal(await w, true);
  assert.equal(await waitForForm("never", 30), false);
  resetForms();
});
