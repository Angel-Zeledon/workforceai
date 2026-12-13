import test from "node:test";
import assert from "node:assert/strict";
import {
  invoiceState, sortInvoices, disputeProblem, resolveProblem, promiseProblem, screeningLabel, needsCompliance, customerProblem,
  creditProblem, fiscalProblem, missingKey, problemKey, warningKey, disclaimerKey, emptyFiscal, sortCustomers, rangeBeforeInterview, parseCountries, isDay,
} from "./finControlsLogic.ts";

const today = "2026-12-13";

test("an invoice in dispute pauses collection and wins over a promise", () => {
  const inv = { id: "F-1", customer: "Acme", dispute: { reason: "monto", status: "open", opened_by: "x", routed_to: "facturación" }, promises: [{ id: "p", date: "2027-01-01", amount: 1, status: "open" }] };
  assert.equal(invoiceState(inv, today), "dispute");
  assert.equal(invoiceState({ ...inv, dispute: { ...inv.dispute, status: "resolved" } }, today), "promise");
});

test("a promise past its date is broken, a kept one is nothing", () => {
  const mk = (date, status) => ({ id: "F-2", customer: "B", promises: [{ id: "p", date, amount: 5, status }] });
  assert.equal(invoiceState(mk("2026-12-01T00:00:00Z", "open"), today), "broken");
  assert.equal(invoiceState(mk("2026-12-20T00:00:00Z", "open"), today), "promise");
  assert.equal(invoiceState(mk("2026-12-01T00:00:00Z", "kept"), today), "clear");
  assert.equal(invoiceState({ id: "F-3", customer: "C" }, today), "clear");
});

test("what needs attention comes first", () => {
  const list = [
    { id: "F-4", customer: "x" },
    { id: "F-3", customer: "x", promises: [{ id: "p", date: "2027-02-01", amount: 1, status: "open" }] },
    { id: "F-2", customer: "x", promises: [{ id: "p", date: "2026-11-01", amount: 1, status: "open" }] },
    { id: "F-1", customer: "x", dispute: { reason: "r", status: "open", opened_by: "x", routed_to: "facturación" } },
  ];
  assert.deepEqual(sortInvoices(list, today).map((i) => i.id), ["F-1", "F-2", "F-3", "F-4"]);
});

test("forms say what is missing in the order of the page", () => {
  assert.equal(disputeProblem("F", "monto mal"), "fin.err.invoice");
  assert.equal(disputeProblem("F-10", "mal"), "fin.err.reason");
  assert.equal(disputeProblem("F-10", "monto mal facturado"), "");
  assert.equal(resolveProblem("ok"), "fin.err.note");
  assert.equal(resolveProblem("nota de crédito emitida"), "");
  assert.equal(promiseProblem("F-10", "15/01/2027", "5", today), "fin.err.date");
  assert.equal(promiseProblem("F-10", "2026-12-01", "5", today), "fin.err.date");
  assert.equal(promiseProblem("F-10", "2027-01-15", "0", today), "fin.err.amount");
  assert.equal(promiseProblem("F-10", "2027-01-15", "100", today), "");
  assert.ok(isDay("2027-01-15") && !isDay("2027-13-45") && !isDay("hoy"));
});

test("an unverified screening is never shown as clear", () => {
  assert.deepEqual(screeningLabel(undefined), { key: "fin.screen.none", tone: "mute" });
  assert.equal(screeningLabel({ status: "unverified" }).tone, "warn");
  assert.equal(screeningLabel({ status: "unverified" }).key, "fin.screen.unverified");
  assert.equal(screeningLabel({ status: "clear" }).tone, "ok");
  assert.equal(screeningLabel({ status: "potential_match" }).tone, "warn");
  assert.equal(screeningLabel({ status: "blocked" }).tone, "err");
  assert.equal(screeningLabel({ status: "accepted_unverified" }).key, "fin.screen.accepted");
  assert.ok(needsCompliance({ status: "potential_match" }) && needsCompliance({ status: "unverified" }) && !needsCompliance({ status: "clear" }) && !needsCompliance(undefined));
});

test("client, credit and fiscal drafts", () => {
  assert.equal(customerProblem("A", "", ""), "fin.err.name");
  assert.equal(customerProblem("Acme", "", "MEX"), "fin.err.country");
  assert.equal(customerProblem("Acme", "123", "MX"), "fin.err.taxId");
  assert.equal(customerProblem("Acme", "ACM010203AB1", "MX"), "");
  assert.equal(creditProblem("0", "MXN"), "fin.err.amount");
  assert.equal(creditProblem("5000", "PESOS"), "fin.err.currency");
  assert.equal(creditProblem("5000", "mxn"), "");
  const d = { ...emptyFiscal(), name: "Acme SA de CV", rfc: "ACM010203AB1", regime: "601", postal_code: "06600" };
  assert.equal(fiscalProblem(d), "");
  assert.equal(fiscalProblem({ ...d, regime: "6" }), "fin.err.regime");
  assert.equal(fiscalProblem({ ...d, postal_code: "066" }), "fin.err.postal");
  assert.equal(fiscalProblem({ ...d, rfc: "ACM" }), "fin.err.rfc");
});

test("clients that cannot be invoiced yet come first", () => {
  const c = (name, ready) => ({ key: name, name, readiness: { ready } });
  assert.deepEqual(sortCustomers([c("B", true), c("C", false), c("A", true)]).map((x) => x.name), ["C", "A", "B"]);
});

test("the interview range rule is on unless turned off; countries are read as two-letter codes", () => {
  assert.equal(rangeBeforeInterview(null), true);
  assert.equal(rangeBeforeInterview({ hiring: {} }), true);
  assert.equal(rangeBeforeInterview({ hiring: { range_before_interview: false } }), false);
  assert.deepEqual(parseCountries("es, mx;ES co"), { codes: ["CO", "ES", "MX"], bad: [] });
  assert.deepEqual(parseCountries("ESP, mx"), { codes: ["MX"], bad: ["ESP"] });
  assert.deepEqual(parseCountries(""), { codes: [], bad: [] });
});

test("the codes of the server become i18n keys the screens translate", () => {
  assert.equal(missingKey("screening_unverified"), "fin.missing.screening_unverified");
  assert.equal(problemKey("rfc_format"), "fin.fiscal.problem.rfc_format");
  assert.equal(warningKey("name_society"), "fin.fiscal.warning.name_society");
  assert.equal(disclaimerKey("mx_format_only"), "fin.disc.mx_format_only");
  assert.equal(disclaimerKey("id_presence_only"), "fin.disc.id_presence_only");
  assert.equal(disclaimerKey(undefined), "fin.disc.mx_format_only");
});
