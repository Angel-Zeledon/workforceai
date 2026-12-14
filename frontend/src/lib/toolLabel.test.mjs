import assert from "node:assert/strict";
import { test } from "node:test";
import { toolLabel } from "./toolLabel.ts";

test("tool ids read as words", () => {
  assert.equal(toolLabel("create_purchase_order", "es"), "Crear orden de compra");
  assert.equal(toolLabel("create_purchase_order", "en"), "Create purchase order");
  assert.equal(toolLabel("create_vendor_bill", "es"), "Crear factura de proveedor");
  assert.equal(toolLabel("get_asiento", "es"), "Consultar asiento contable");
  assert.equal(toolLabel("get_account_balance", "es"), "Consultar saldo de cuenta");
  assert.equal(toolLabel("list_vendors", "pt").includes("_"), false);
});
test("an unknown word stays and no underscore reaches the screen", () => {
  assert.equal(toolLabel("frobnicate_widget", "es").includes("_"), false);
  assert.equal(toolLabel("", "es"), "");
});

import { readableName } from "./toolLabel.ts";
test("readableName keeps real names and reads ids", () => {
  assert.equal(readableName("Crear orden de compra", "es"), "Crear orden de compra");
  assert.equal(readableName("erp.create_vendor_bill", "es"), "Crear factura de proveedor");
});
