// Run: node --test src/lib/docTemplatesLogic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { mappingIssues, parseUses, serverMessage, setColumn, sizeLabel, uploadProblem, visibleTerms } from "./docTemplatesLogic.ts";

test("macro files and other types are refused before uploading", () => {
  assert.equal(uploadProblem("cuadre.xlsm", 100), "dtp.err.macro");
  assert.equal(uploadProblem("carta.DOCM", 100), "dtp.err.macro");
  assert.equal(uploadProblem("notas.txt", 100), "dtp.err.type");
  assert.equal(uploadProblem("cuadre.xlsx", 0), "dtp.err.empty");
  assert.equal(uploadProblem("cuadre.xlsx", 30 * 1024 * 1024), "dtp.err.big");
  assert.equal(uploadProblem("Carta.DOCX", 5000), "");
});

test("the kinds of request are split, trimmed and not repeated", () => {
  assert.deepEqual(parseUses(" conciliación, Cuadre ;conciliación\n"), ["conciliación", "Cuadre"]);
  assert.deepEqual(parseUses(""), []);
});

const map = { sheets: [{ sheet: "Pagos", header_row: 5, first_data_row: 6, last_data_row: 6, table: "pagos", columns: [{ col: "A", header: "Fecha", field: "fecha", type: "date" }, { col: "B", header: "Monto", type: "currency" }] }] };

test("mapping issues: nothing to fill, unnamed columns, repeated names", () => {
  assert.deepEqual(mappingIssues({}), ["dtp.issue.nothing"]);
  assert.deepEqual(mappingIssues(map), []);
  const none = setColumn(map, 0, 0, { field: "" });
  assert.deepEqual(mappingIssues(none), ["dtp.issue.nocols"]);
  const dupe = setColumn(setColumn(map, 0, 1, { field: "Fecha" }), 0, 0, {});
  assert.deepEqual(mappingIssues(dupe), ["dtp.issue.dupe"]);
});

test("setColumn does not change the original", () => {
  const next = setColumn(map, 0, 1, { field: "monto", required: true });
  assert.equal(map.sheets[0].columns[1].field, undefined);
  assert.equal(next.sheets[0].columns[1].field, "monto");
  assert.equal(next.sheets[0].columns[1].required, true);
});

test("glossary filter: country keeps global terms, search covers synonyms and forbidden words", () => {
  const terms = [
    { id: "1", term: "Finiquito", definition: "Pago al terminar la relación", country: "MX", aliases: ["liquidación"], forbidden: [] },
    { id: "2", term: "Póliza", definition: "Asiento contable", country: "", aliases: [], forbidden: ["voucher"] },
    { id: "3", term: "Finiquito", definition: "Saldo y liquidación", country: "ES", aliases: [], forbidden: [] },
  ];
  assert.deepEqual(visibleTerms(terms, "MX", "").map((t) => t.id), ["1", "2"]);
  assert.deepEqual(visibleTerms(terms, "", "voucher").map((t) => t.id), ["2"]);
  assert.deepEqual(visibleTerms(terms, "", "liquidación").map((t) => t.id).sort(), ["1", "3"]);
});

test("the server's own sentence is shown; a bare code is not", () => {
  assert.equal(serverMessage({ body: { message: "El archivo es demasiado grande." } }), "El archivo es demasiado grande.");
  assert.equal(serverMessage({ body: { error: "bad_request" } }), "");
  assert.equal(serverMessage(null), "");
});

test("sizes read like people say them", () => {
  assert.equal(sizeLabel(500), "500 B");
  assert.equal(sizeLabel(2048), "2 KB");
  assert.equal(sizeLabel(3 * 1024 * 1024), "3.0 MB");
});
