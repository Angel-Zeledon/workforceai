// Unit tests of the library of requests (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { fieldsOf, fillText, missingFields, fieldLabel, validate, matches, groupForPicker, sortForManager, normalizeItem, unused } from "./requestLibraryLogic.ts";

const item = (o) => normalizeItem({ id: "x", title: "t", text: "t", status: "published", office_id: "ventas", uses: 0, ...o });

test("fieldsOf: order of appearance, no repeats, trims, ignores empty and broken blanks", () => {
  assert.deepEqual(fieldsOf("Resume {{cliente}} de {{ mes }} y {{cliente}} {{}} {{x"), ["cliente", "mes"]);
  assert.deepEqual(fieldsOf("sin huecos"), []);
});

test("fillText: fills what was written, keeps an empty blank visible", () => {
  assert.equal(fillText("Nómina de {{mes}} para {{cliente}}", { mes: " mayo ", cliente: "" }), "Nómina de mayo para {{cliente}}");
  assert.equal(fillText("{{a}} y {{a}}", { a: "uno" }), "uno y uno");
});

test("missingFields and fieldLabel", () => {
  assert.deepEqual(missingFields(["a", "b"], { a: "x", b: "  " }), ["b"]);
  assert.equal(fieldLabel("cliente_final"), "Cliente final");
});

test("validate: title, text, lengths and number of blanks", () => {
  assert.equal(validate({ title: " ", text: "x" }), "title");
  assert.equal(validate({ title: "t", text: "" }), "text");
  assert.equal(validate({ title: "a".repeat(121), text: "x" }), "titleLong");
  assert.equal(validate({ title: "t", text: "a".repeat(4001) }), "textLong");
  assert.equal(validate({ title: "t", text: Array.from({ length: 13 }, (_, i) => `{{f${i}}}`).join(" ") }), "fields");
  assert.equal(validate({ title: "t", text: "Hola {{x}}" }), null);
});

test("matches: no accents, no case", () => {
  assert.ok(matches({ title: "Nómina del mes", text: "" }, "NOMINA"));
  assert.ok(!matches({ title: "Nómina", text: "contrato" }, "factura"));
  assert.ok(matches({ title: "a", text: "b" }, "  "));
});

test("groupForPicker: my department, the company, my own; archived out; most used first", () => {
  const items = [
    item({ id: "1", title: "A", uses: 1 }), item({ id: "2", title: "B", uses: 5 }),
    item({ id: "3", title: "C", office_id: "general" }), item({ id: "4", title: "D", office_id: "rrhh" }),
    item({ id: "5", title: "E", status: "private", office_id: "", mine: true }), item({ id: "6", title: "F", status: "archived" }),
    item({ id: "7", title: "G", status: "proposed", mine: true, office_id: "ventas" }),
  ];
  const g = groupForPicker(items, "", ["general", "ventas"]);
  assert.deepEqual(g.map((x) => x.key), ["office", "company", "mine"]);
  assert.deepEqual(g[0].items.map((i) => i.id), ["2", "1"]);
  assert.deepEqual(g[2].items.map((i) => i.id), ["5", "7"]);
  assert.deepEqual(groupForPicker(items, "zzz", ["ventas"]), []);
});

test("sortForManager: proposals wait first; unused counts published ones only", () => {
  const l = [item({ id: "a", status: "archived" }), item({ id: "b", uses: 2 }), item({ id: "c", status: "proposed" }), item({ id: "d", uses: 9 })];
  assert.deepEqual(sortForManager(l).map((i) => i.id), ["c", "d", "b", "a"]);
  assert.equal(unused(l), 0);
  assert.equal(unused([item({ uses: 0 }), item({ uses: 0, status: "archived" })]), 1);
});

test("normalizeItem: odd answers get defaults", () => {
  const n = normalizeItem({ id: "z", text: "Hola {{x}}", status: "nope" });
  assert.equal(n.status, "private"); assert.deepEqual(n.fields, ["x"]); assert.equal(n.uses, 0);
});
