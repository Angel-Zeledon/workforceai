import test from "node:test";
import assert from "node:assert/strict";
import { tradeOf, resolveSection, SECTIONS, pesos, tone } from "./tradesLogic.ts";

test("each department gets its own tab by name; Cumplimiento alone stays Legal", () => {
  assert.equal(tradeOf("Tesorería"), "treasury");
  assert.equal(tradeOf("Treasury"), "treasury");
  assert.equal(tradeOf("Riesgos y auditoría interna"), "compliance");
  assert.equal(tradeOf("Auditoría interna"), "compliance");
  assert.equal(tradeOf("Calidad y EHS"), "quality");
  assert.equal(tradeOf("Seguridad e higiene"), "quality");
  assert.equal(tradeOf("Cumplimiento"), null);
  assert.equal(tradeOf("Legal"), null);
  assert.equal(tradeOf("Finanzas"), null);
  assert.equal(tradeOf(undefined), null);
});

test("an unknown section falls back to the first", () => {
  assert.equal(resolveSection("treasury", "nope"), "accounts");
  assert.equal(resolveSection("quality", "docs"), "docs");
});

test("every create form builds a body for its office, and money travels in cents", () => {
  const acc = SECTIONS.treasury[0].create;
  const b = acc.build({ bank: "BBVA", alias: "Nómina", currency: "MXN", account_ref: "012345678901234567", signer: "u1", max_amount: "1,500.50", until: "2027-01-01" }, "off1");
  assert.equal(b.office_id, "off1");
  assert.equal(b.signatories[0].max_amount, 150050);
  assert.equal(b.signatories[0].unlimited, false);
  for (const t of Object.keys(SECTIONS)) for (const s of SECTIONS[t]) if (s.create) assert.equal(s.create.build({}, "o").office_id ?? "o", "o");
});

test("a payment batch can be released only once approved, and approved only once submitted", () => {
  const acts = Object.fromEntries(SECTIONS.treasury.find((s) => s.key === "batches").actions.map((a) => [a.key, a]));
  assert.ok(acts.submit.when({ status: "draft" }) && !acts.submit.when({ status: "approved" }));
  assert.ok(acts.approve.when({ status: "submitted" }) && !acts.approve.when({ status: "draft" }));
  assert.ok(acts.release.when({ status: "approved" }) && !acts.release.when({ status: "submitted" }));
});

test("money and tones", () => {
  assert.match(pesos(150050), /1,500\.50/);
  assert.equal(tone("expired"), "err");
  assert.equal(tone("released"), "ok");
  assert.equal(tone("draft"), "warn");
});
