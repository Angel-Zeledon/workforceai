// Unit tests of «Modelo de IA» › models by department (run: npm run test:unit). Contract: backend/internal/api/modelpolicy.go.
import assert from "node:assert/strict";
import { test } from "node:test";
import { accessSummary, deptRows, isRuleDirty, selectableModels } from "./deptModelsLogic.ts";
import { classifyError } from "./errorsCore.ts";

const all = { mode: "all" }, local = { mode: "local" };
const dept = (office_id, name, parent_id, access, access_from = "", available_models = []) =>
  ({ office_id, name, parent_id, own: "", effective: "", access, access_effective: [], access_from, available_models });
const view = (departments, over = {}) => ({
  org: { tiers: {}, adaptive: null, adaptive_small: 0, order: [] }, install: { tiers: {}, adaptive: false, adaptive_small: 0, order: [] },
  effective: { tiers: {}, adaptive: null, adaptive_small: 0, order: [] }, configured_providers: [], default_provider: "", can_edit: true,
  models: [
    { id: "ollama/qwen", label: "Qwen", provider: "ollama", provider_label: "Ollama", model: "qwen", local: true },
    { id: "openai/gpt", label: "GPT", provider: "openai", provider_label: "OpenAI", model: "gpt", local: false },
  ], departments, ...over,
});
const tree = view([
  dept("nomina", "Nómina", "rh", all, "rh", ["ollama/qwen"]),
  dept("ventas", "Ventas", "", { mode: "list", models: ["openai/gpt"] }, "ventas", ["openai/gpt"]),
  dept("rh", "RR. HH.", "", local, "rh", ["ollama/qwen"]),
  dept("legal", "Legal", "", all, "", ["ollama/qwen", "openai/gpt"]),
]);

test("a sub-department comes right under the one above, one step in", () => {
  assert.deepEqual(deptRows(tree).map((r) => [r.id, r.depth]), [["ventas", 0], ["rh", 0], ["nomina", 1], ["legal", 0]]);
});

test("the accounts without a department come first", () => {
  assert.equal(deptRows(view([], { general: dept("general", "General", "", local, "general") }))[0].id, "general");
});

test("a sub-department is only offered what the branch above lets it use", () => {
  assert.deepEqual(selectableModels(tree, "nomina"), ["ollama/qwen"]);
  assert.deepEqual(selectableModels(tree, "rh"), ["ollama/qwen", "openai/gpt"]); // its own rule does not limit what it can change to
  const chosen = view([dept("a", "A", "", { mode: "list", models: ["openai/gpt"] }, "a"), dept("b", "B", "a", all, "a"), dept("c", "C", "b", all, "a")]);
  assert.deepEqual(selectableModels(chosen, "c"), ["openai/gpt"]);
  assert.deepEqual(selectableModels(view([dept("a", "A", "", { mode: "deny" }, "a"), dept("b", "B", "a", all, "a")]), "b"), []);
});

test("what a department may use, in one line", () => {
  const by = Object.fromEntries(deptRows(tree).map((r) => [r.id, accessSummary(r)]));
  assert.deepEqual(by.nomina, { key: "dmodel.inherited", vars: { name: "RR. HH." } });
  assert.deepEqual(by.rh, { key: "dmodel.local" });
  assert.deepEqual(by.legal, { key: "dmodel.all" });
  assert.deepEqual(by.ventas, { key: "dmodel.list", vars: { count: 1 } });
});

test("a rule changes when its mode or its models do, not their order", () => {
  assert.equal(isRuleDirty({ mode: "list", models: ["a", "b"] }, { mode: "list", models: ["b", "a"] }), false);
  assert.equal(isRuleDirty({ mode: "list", models: ["a"] }, { mode: "list", models: ["b"] }), true);
  assert.equal(isRuleDirty(all, local), true);
  assert.equal(isRuleDirty({ mode: "all", models: [] }, all), false);
});

test("a refusal says which department would be left without a model", () => {
  const p = classifyError({ status: 422, code: "department_without_model", message: "x", body: { params: { department: "Nómina" } } });
  assert.equal(p.titleKey, "err.c.department_without_model");
  assert.equal(p.vars.department, "Nómina");
  assert.equal(classifyError({ status: 422, code: "department_model_unavailable", message: "x" }).titleKey, "err.c.department_model");
});
