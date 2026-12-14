// Unit tests of the model routing screen (run: npm run test:unit). Contract: backend/internal/application/modelrouting.go.
import assert from "node:assert/strict";
import { test } from "node:test";
import { addToOrder, capState, deptRows, draftOf, isDirty, modelSource, moveInOrder, problems, providerName, removeFromOrder, toInput } from "./modelRoutingLogic.ts";

const view = (over = {}) => ({
  org: { tiers: {}, adaptive: null, adaptive_small: 0, order: [] },
  install: { tiers: { small: { ollama: "llama3.2:3b" } }, adaptive: true, adaptive_small: 1200, order: ["ollama", "openai"] },
  effective: { tiers: {}, adaptive: true, adaptive_small: 1200, order: ["ollama", "openai"] },
  departments: [], configured_providers: ["ollama", "openai"], default_provider: "ollama", can_edit: true, ...over,
});

test("with nothing of the organization the draft is empty and sends nothing: the installation decides", () => {
  const d = draftOf(view());
  assert.deepEqual(toInput(d), { tiers: {}, adaptive: null, adaptive_small: 0, order: [] });
  assert.equal(d.adaptive, "inherit");
  assert.equal(isDirty(d, draftOf(view())), false);
});

test("an explicit off is a value of the organization, not 'inherit'", () => {
  const d = draftOf(view({ org: { tiers: {}, adaptive: false, adaptive_small: 800, order: ["openai"] } }));
  assert.equal(d.adaptive, "off");
  assert.deepEqual(toInput(d), { tiers: {}, adaptive: false, adaptive_small: 800, order: ["openai"] });
  assert.equal(toInput({ ...d, adaptive: "on" }).adaptive, true);
  assert.equal(toInput({ ...d, adaptive: "inherit" }).adaptive, null);
});

test("blank models are dropped (they fall back to the installation's); names are trimmed", () => {
  const d = draftOf(view());
  d.tiers.small.openai = "  gpt-4.1-mini ";
  d.tiers.large.openai = "   ";
  assert.deepEqual(toInput(d).tiers, { small: { openai: "gpt-4.1-mini" } });
  assert.equal(isDirty(d, draftOf(view())), true);
});

test("which model is shown for a tier and provider, and where it comes from", () => {
  const v = view();
  const d = draftOf(v);
  assert.deepEqual(modelSource(v, d, "small", "ollama"), { value: "llama3.2:3b", source: "install" });
  d.tiers.small.ollama = "llama3.2:1b";
  assert.deepEqual(modelSource(v, d, "small", "ollama"), { value: "llama3.2:1b", source: "org" });
  assert.deepEqual(modelSource(v, d, "large", "openai"), { value: "", source: "none" });
});

test("problems the person can fix before saving", () => {
  const d = draftOf(view());
  assert.deepEqual(problems(d), []);
  d.tiers.small.openai = "bad name; drop";
  d.adaptiveSmall = "50";
  assert.deepEqual(problems(d).map((x) => x.field), ["small.openai", "adaptiveSmall"]);
  d.tiers.small.openai = "gpt-4.1-mini";
  d.adaptiveSmall = "800";
  assert.deepEqual(problems(d), []);
});

test("the fallback order: add once, move, remove", () => {
  let o = addToOrder([], "openai");
  o = addToOrder(o, "ollama");
  assert.deepEqual(addToOrder(o, "openai"), ["openai", "ollama"]);
  assert.deepEqual(moveInOrder(o, 1, -1), ["ollama", "openai"]);
  assert.equal(moveInOrder(o, 0, -1), o); // already first
  assert.deepEqual(removeFromOrder(o, "openai"), ["ollama"]);
});

test("departments are listed as a tree and say where their ceiling comes from", () => {
  const dept = (office_id, parent_id, own, effective, from) => ({ office_id, name: office_id, parent_id, own, effective, from });
  const rows = deptRows([
    dept("prov", "cxp", "large", "small", "cxp"), dept("ventas", "general", "", "", undefined),
    dept("fin", "general", "", "small", "cxp"), dept("cxp", "fin", "small", "small", "cxp"),
  ]);
  assert.deepEqual(rows.map((r) => [r.d.office_id, r.depth]), [["ventas", 0], ["fin", 0], ["cxp", 1], ["prov", 2]]);
  assert.equal(capState(dept("cxp", "fin", "small", "small", "cxp")), "own");
  assert.equal(capState(dept("prov", "cxp", "large", "small", "cxp")), "inherited"); // looser below the strict one changes nothing
  assert.equal(capState(dept("ventas", "general", "", "", undefined)), "none");
});

test("provider names: brands as people know them, 'custom' translated", () => {
  assert.equal(providerName("openai", "Otro"), "OpenAI");
  assert.equal(providerName("custom", "Otro"), "Otro");
  assert.equal(providerName("something_new", "Otro"), "something_new");
});
