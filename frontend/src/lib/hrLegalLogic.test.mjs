import test from "node:test";
import assert from "node:assert/strict";
import { orderFindings, noticeText, contractTone, missingText, packBadge, envelopeText, hrErrorText, findingSummary } from "./hrLegalLogic.ts";

test("exceptions: unresolved first, alerts before warnings", () => {
  const f = [
    { code: "a", severity: "info", employee: "1", message: "", resolved: false },
    { code: "b", severity: "alert", employee: "2", message: "", resolved: true },
    { code: "c", severity: "alert", employee: "3", message: "", resolved: false },
    { code: "d", severity: "warning", employee: "4", message: "", resolved: false },
  ];
  assert.deepEqual(orderFindings(f).map((x) => x.code), ["c", "d", "a", "b"]);
  assert.match(findingSummary({ id: "x", period: "p", employees: 1, compared_with: "", notes: [], findings: f }), /3 excepciones abiertas, 1 por revisar/);
});

test("notice deadline in words", () => {
  assert.equal(noticeText(undefined), "Sin fecha límite");
  assert.equal(noticeText(0), "La fecha límite de aviso es hoy");
  assert.equal(noticeText(1), "Faltan 1 día para avisar");
  assert.equal(noticeText(12), "Faltan 12 días para avisar");
  assert.equal(noticeText(-3), "La fecha límite pasó hace 3 días");
});

test("contract tone: unconfirmed rows are a guess, passed deadlines are bad", () => {
  assert.equal(contractTone({ confirmed: false, status: "active" }), "warn");
  assert.equal(contractTone({ confirmed: true, status: "active", days_to_notice: -1 }), "bad");
  assert.equal(contractTone({ confirmed: true, status: "active", days_to_notice: 20 }), "warn");
  assert.equal(contractTone({ confirmed: true, status: "active", days_to_notice: 200 }), "ok");
  assert.equal(contractTone({ confirmed: true, status: "renewed", days_to_notice: -50 }), "mute");
});

test("what the extraction did not find is said, not invented", () => {
  assert.equal(missingText({ missing: [] }), "");
  assert.equal(missingText({ missing: ["notice", "end"] }), "No encontré: el preaviso, la fecha de vencimiento. Complétalo a mano.");
});

test("pack badge", () => {
  assert.equal(packBadge({ affects_employment: false }).tone, "mute");
  assert.equal(packBadge({ affects_employment: true, delivered: false, blocks: true }).tone, "bad");
  assert.equal(packBadge({ affects_employment: true, delivered: true, stale: true }).tone, "warn");
  assert.equal(packBadge({ affects_employment: true, delivered: true, stale: false }).text, "Entregado");
});

test("envelope and error sentences carry no codes", () => {
  assert.equal(envelopeText({ status: "signed" }), "Firmada y archivada");
  for (const s of [403, 404, 500]) assert.doesNotMatch(hrErrorText(s), /\b[45]\d\d\b|status|forbidden|not_found/i);
});
