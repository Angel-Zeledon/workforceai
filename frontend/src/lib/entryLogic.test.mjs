// Unit tests of the single entry of the employee chat (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { normalizeRoute, answeredLabel, optionLabel, questionLabels, loadPin, savePin, togglePin } from "./entryLogic.ts";

const ana = { id: "ana", name: "Ana Ruiz", role: "accounting", title: "Contadora", department: "Contabilidad" };
const leo = { id: "leo", name: "Leo", role: "buyer", title: "Compras", department: "" };

test("normalizeRoute: send, ask and none; anything odd is none", () => {
  assert.equal(normalizeRoute({ action: "send", agent: "ana", reason: "best_match", options: [], agents: [ana] }).agent, "ana");
  const ask = normalizeRoute({ action: "ask", agent: "", options: ["ana", "leo"], agents: [ana, leo] });
  assert.equal(ask.action, "ask"); assert.deepEqual(ask.options, ["ana", "leo"]);
  assert.equal(normalizeRoute({ action: "ask", options: ["ana"] }).action, "none"); // one option is not a question
  assert.equal(normalizeRoute({ action: "send", agent: "" }).action, "none");
  assert.equal(normalizeRoute(null).action, "none");
  assert.equal(normalizeRoute({ action: "none" }).agent, "");
});

test("answeredLabel: «Ana (Contabilidad)»", () => {
  assert.equal(answeredLabel(ana), "Ana (Contabilidad)");
  assert.equal(answeredLabel(leo), "Leo");
  assert.equal(answeredLabel(undefined), "");
});

test("question labels: department, else position, no repeats", () => {
  assert.equal(optionLabel(ana), "Contabilidad");
  assert.equal(optionLabel(leo), "Compras");
  assert.deepEqual(questionLabels(["ana", "leo", "ana", "zz"], [ana, leo]), ["Contabilidad", "Compras"]);
});

test("pin: toggles, is saved per person and dropped when the agent is no longer theirs", () => {
  assert.equal(togglePin("", "ana"), "ana");
  assert.equal(togglePin("ana", "ana"), "");
  assert.equal(togglePin("ana", "leo"), "leo");
  const mem = new Map();
  const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v), removeItem: (k) => mem.delete(k) };
  savePin(store, "u1", "ana");
  assert.equal(loadPin(store, "u1", ["ana", "leo"]), "ana");
  assert.equal(loadPin(store, "u2", ["ana", "leo"]), ""); // another person
  assert.equal(loadPin(store, "u1", ["leo"]), ""); // lost the agent
  savePin(store, "u1", "");
  assert.equal(loadPin(store, "u1", ["ana"]), "");
  assert.equal(loadPin(null, "u1", ["ana"]), "");
});
