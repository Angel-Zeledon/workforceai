import test from "node:test";
import assert from "node:assert/strict";
import { askableOffices, fieldsText, isOpen, mineOf, missingRequired, parseFields, parsePaths, queueOf, requestOfTarget, statusKey, toDecide } from "./xreqLogic.ts";

test("status keys: the five states the owner asked for, plus failed and withdrawn; unknown reads as sent", () => {
  for (const s of ["sent", "accepted", "running", "delivered", "rejected", "failed", "cancelled"]) assert.equal(statusKey(s), `xreq.status.${s}`);
  assert.equal(statusKey("weird"), "xreq.status.sent");
  assert.ok(isOpen("running") && isOpen("sent") && !isOpen("delivered") && !isOpen("rejected"));
});

test("the lists split by what the person is to each request", () => {
  const a = { id: "a", as_requester: true, as_receiver: false, can_decide: false };
  const b = { id: "b", as_requester: false, as_receiver: true, can_decide: true };
  assert.deepEqual(mineOf([a, b]).map((x) => x.id), ["a"]);
  assert.deepEqual(queueOf([a, b]).map((x) => x.id), ["b"]);
  assert.deepEqual(toDecide([a, b]).map((x) => x.id), ["b"]);
});

test("required fields and the departments that can be asked", () => {
  const t = { fields: [{ key: "k1", label: "Contraparte", kind: "text", required: true }, { key: "k2", label: "Nota", kind: "text", required: false }] };
  assert.deepEqual(missingRequired(t, { k1: "  " }), ["Contraparte"]);
  assert.deepEqual(missingRequired(t, { k1: "ACME" }), []);
  const dir = [{ office_id: "legal", office_name: "Legal", types: [1] }, { office_id: "ventas", office_name: "Ventas", types: [1] }, { office_id: "rrhh", office_name: "RR. HH.", types: [] }];
  assert.deepEqual(askableOffices(dir, "ventas").map((d) => d.office_id), ["legal"]);
});

test("the form is typed as text: one question per line, * required, (fecha) and (largo) set the kind", () => {
  const f = parseFields("Contraparte*\nFecha límite (fecha)\n\nDetalle (largo)*");
  assert.deepEqual(f.map((x) => [x.label, x.kind, x.required]), [["Contraparte", "text", true], ["Fecha límite", "date", false], ["Detalle", "longtext", true]]);
  assert.equal(parseFields(fieldsText(f)).length, 3);
  assert.deepEqual(parsePaths(" /Offices/Ventas/a.md \n\n/Offices/Ventas/b.md"), ["/Offices/Ventas/a.md", "/Offices/Ventas/b.md"]);
  assert.equal(requestOfTarget("/pedidos?request=abc%20d"), "abc d");
  assert.equal(requestOfTarget("/pedidos"), "");
});
