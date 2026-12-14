import test from "node:test";
import assert from "node:assert/strict";
import {
  rolesFor, mappingFromPicks, columnLabels, buildForm, nextStep, decodeBase64, pendingKey, isFinanceDepartment, financeSuggestion, watchInstruction,
  watchTrigger, folderUnder, decisionBody, setAll, easyPairs, decidedCount, picksFromMapping, cleanAccount, money,
} from "./finReportLogic.ts";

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

test("a department is finance-type by its name or the ones above it", () => {
  assert.equal(isFinanceDepartment(["Finanzas", "Cuentas por pagar"]), true);
  assert.equal(isFinanceDepartment(["Dirección", "Tesorería"]), true);
  assert.equal(isFinanceDepartment(["Contabilidad"]), true);
  assert.equal(isFinanceDepartment(["Compras nacionales"]), true);
  assert.equal(isFinanceDepartment(["Recursos Humanos", "Ventas"]), false);
});

test("the chat suggests the register for a ZIP or XML and the reconciliation for a statement", () => {
  assert.equal(financeSuggestion(["nov.zip"]), "register");
  assert.equal(financeSuggestion(["A1.XML", "foto.png"]), "register");
  assert.equal(financeSuggestion(["extracto.sta"]), "statement");
  assert.equal(financeSuggestion(["camt053.xml"]), "statement");
  assert.equal(financeSuggestion(["notas.docx", "foto.png"]), null);
  assert.equal(financeSuggestion([]), null);
});

test("the watched folder is built inside the department's folder and never climbs out", () => {
  assert.equal(folderUnder("/Offices/Finanzas/", "Facturas recibidas"), "/Offices/Finanzas/Facturas recibidas");
  assert.equal(folderUnder("/Offices/Finanzas", "../../Otro/./x"), "/Offices/Finanzas/Otro/x");
  assert.equal(folderUnder("/Offices/Finanzas", "  "), "/Offices/Finanzas");
  const tr = watchTrigger("/Offices/Finanzas/Facturas", "/Offices/Finanzas/Registros");
  assert.equal(tr.kind, "folder");
  assert.equal(tr.folder_path, "/Offices/Finanzas/Facturas");
  assert.ok(tr.instruction.length < 2000 && tr.instruction.includes("cfdi_register") && tr.instruction.includes("No registres nada"));
  assert.ok(watchInstruction("/a", "/b").includes("/b"));
});

test("a batch sends only what was decided, in a stable order", () => {
  assert.deepEqual(decisionBody({ p2: "reject", p1: "confirm", p3: "", p0: "confirm" }), { confirm: ["p0", "p1"], reject: ["p2"] });
  assert.deepEqual(decisionBody({}), { confirm: [], reject: [] });
  const pairs = [
    { id: "a", diff: 0, days: 1, a: [], b: [], layer: "sugerida", reason: "" },
    { id: "b", diff: 100, days: 1, a: [], b: [], layer: "sugerida", reason: "" },
    { id: "c", diff: 0, days: 9, a: [], b: [], layer: "sugerida", reason: "" },
  ];
  assert.deepEqual(easyPairs(pairs).map((p) => p.id), ["a"]);
  assert.deepEqual(setAll(pairs, "reject"), { a: "reject", b: "reject", c: "reject" });
  assert.equal(decidedCount({ a: "confirm", b: "", c: "reject" }), 2);
});

test("a stored mapping goes back to the pickers, accounts are cleaned, money is formatted", () => {
  assert.deepEqual(picksFromMapping({ header_row: 0, cols: { date: 0, amount: 3 } }), { date: 0, amount: 3 });
  assert.equal(cleanAccount(" BBVA/0123?x "), "BBVA0123x");
  assert.equal(money(1234.5, "es-MX"), "1,234.50");
});
