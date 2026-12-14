import test from "node:test";
import assert from "node:assert/strict";
import { rolesFor, mappingFromPicks, columnLabels, buildForm, nextStep, decodeBase64, pendingKey } from "./finReportLogic.ts";

test("reconciliation needs a bank file and a ledger, the others take any file", () => {
  assert.deepEqual(rolesFor("reconcile"), ["bank", "ledger"]);
  assert.deepEqual(rolesFor("cfdi_register"), [""]);
});

test("a mapping needs a date and an amount, or debit and credit", () => {
  assert.equal(mappingFromPicks({ date: 0 }), null);
  assert.equal(mappingFromPicks({ amount: 2 }), null);
  assert.equal(mappingFromPicks({ date: 0, debit: 3 }), null);
  assert.deepEqual(mappingFromPicks({ date: 0, amount: 2, description: 1, reference: "" }), { header_row: 0, cols: { date: 0, description: 1, amount: 2 } });
  assert.deepEqual(mappingFromPicks({ date: 1, debit: 3, credit: 4 }, 2), { header_row: 2, cols: { date: 1, debit: 3, credit: 4 } });
  assert.equal(mappingFromPicks({ date: -1, amount: 1.5 }), null);
});

test("columns without a header get a numbered name", () => {
  assert.deepEqual(columnLabels(["Fecha", " ", "Monto"], 4, (n) => `Columna ${n}`), ["Fecha", "Columna 2", "Monto", "Columna 4"]);
});

test("the form carries the kind, the mappings and each file under its role", () => {
  const fd = buildForm("reconcile", [{ role: "bank", file: new File(["a"], "b.csv") }, { role: "", file: new File(["c"], "l.csv") }], { tolerance: 1 }, {});
  assert.equal(fd.get("kind"), "reconcile");
  assert.equal(fd.get("args"), '{"tolerance":1}');
  assert.equal(fd.get("bank").name, "b.csv");
  assert.equal(fd.get("file").name, "l.csv");
});

test("an answer either asks for the columns, offers files, or is empty", () => {
  assert.equal(nextStep({ code: "needs_mapping", role: "bank" }), "mapping");
  assert.equal(nextStep({ files: [{ name: "x.xlsx", content_base64: "" }] }), "done");
  assert.equal(nextStep({}), "empty");
  assert.equal(pendingKey(2), "finreport.pending");
  assert.equal(pendingKey(0), "");
  assert.deepEqual([...decodeBase64("AQID")], [1, 2, 3]);
});
