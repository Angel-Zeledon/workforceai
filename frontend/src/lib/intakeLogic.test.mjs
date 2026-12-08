import test from "node:test";
import assert from "node:assert/strict";
import { DATA_CATEGORIES, approverOf, ficheIssue, previewLevel, reasonKey, statusKey, toggleData } from "./intakeLogic.ts";

test("the ficha needs a purpose of some length and at least one kind of data", () => {
  assert.equal(ficheIssue("corto", ["public"]), "purpose");
  assert.equal(ficheIssue("  Concilia facturas de proveedores  ", []), "data");
  assert.equal(ficheIssue("Concilia facturas de proveedores", ["financial"]), null);
  assert.equal(ficheIssue("x".repeat(601), ["public"]), "purpose");
});

test("data categories keep their order and toggle", () => {
  assert.deepEqual(toggleData([], "financial"), ["financial"]);
  assert.deepEqual(toggleData(["public"], "personal_employees"), ["personal_employees", "public"]);
  assert.deepEqual(toggleData(["financial", "public"], "financial"), ["public"]);
  assert.equal(DATA_CATEGORIES.length, 5);
});

test("what is known before hiring: only public data is low, and who approves follows the level", () => {
  assert.equal(previewLevel(["public"]), "low");
  assert.equal(previewLevel(["public", "financial"]), "medium");
  assert.equal(previewLevel(["personal_customers"]), "medium");
  assert.equal(approverOf("low"), "leader");
  assert.equal(approverOf("medium"), "direction");
  assert.equal(approverOf("high"), "direction");
});

test("the status line says when the agent works only in test", () => {
  assert.equal(statusKey({ exists: false, status: "pending", held: false, legacy: true }), "intake.status.none");
  assert.equal(statusKey({ exists: true, status: "pending", held: true, legacy: false }), "intake.status.pending.test");
  assert.equal(statusKey({ exists: true, status: "review", held: true, legacy: false }), "intake.status.review.test");
  assert.equal(statusKey({ exists: true, status: "review", held: false, legacy: true }), "intake.status.review");
  assert.equal(statusKey({ exists: true, status: "approved", held: false, legacy: false }), "intake.status.approved");
  assert.equal(reasonKey("action_pay"), "intake.reason.action_pay");
});
