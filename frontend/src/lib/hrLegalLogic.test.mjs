import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import {
  orderFindings, noticeMsg, contractTone, missingKeys, packBadge, envelopeKey, deniedKey, findingSummary, findingKey, caseTypeKey, peopleOf, nameOf, isHrLegalOffice,
} from "./hrLegalLogic.ts";

test("exceptions: unresolved first, alerts before warnings", () => {
  const f = [
    { code: "a", severity: "info", employee: "1", message: "", resolved: false },
    { code: "b", severity: "alert", employee: "2", message: "", resolved: true },
    { code: "c", severity: "alert", employee: "3", message: "", resolved: false },
    { code: "d", severity: "warning", employee: "4", message: "", resolved: false },
  ];
  assert.deepEqual(orderFindings(f).map((x) => x.code), ["c", "d", "a", "b"]);
  assert.deepEqual(findingSummary({ findings: f }), { key: "hl.p.sum.open", p: { n: 3, alerts: 1 } });
  assert.deepEqual(findingSummary({ findings: [] }), { key: "hl.p.sum.none" });
});

test("notice deadline picks the key and the number", () => {
  assert.deepEqual(noticeMsg(undefined), { key: "hl.notice.none" });
  assert.deepEqual(noticeMsg(0), { key: "hl.notice.today" });
  assert.deepEqual(noticeMsg(1), { key: "hl.notice.left1", p: { n: 1 } });
  assert.deepEqual(noticeMsg(12), { key: "hl.notice.left", p: { n: 12 } });
  assert.deepEqual(noticeMsg(-3), { key: "hl.notice.past", p: { n: 3 } });
});

test("contract tone: unconfirmed rows are a guess, passed deadlines are bad", () => {
  assert.equal(contractTone({ confirmed: false, status: "active" }), "warn");
  assert.equal(contractTone({ confirmed: true, status: "active", days_to_notice: -1 }), "bad");
  assert.equal(contractTone({ confirmed: true, status: "active", days_to_notice: 20 }), "warn");
  assert.equal(contractTone({ confirmed: true, status: "active", days_to_notice: 200 }), "ok");
  assert.equal(contractTone({ confirmed: true, status: "renewed", days_to_notice: -50 }), "mute");
});

test("what the extraction did not find is named, not invented", () => {
  assert.deepEqual(missingKeys({ missing: [] }), []);
  assert.deepEqual(missingKeys({ missing: ["notice", "zzz"] }), ["hl.missing.notice", "hl.missing.other"]);
});

test("pack badge", () => {
  assert.equal(packBadge({ affects_employment: false }).tone, "mute");
  assert.deepEqual(packBadge({ affects_employment: true, delivered: false, blocks: true }), { key: "hl.pack.blocks", tone: "bad" });
  assert.equal(packBadge({ affects_employment: true, delivered: true, stale: true }).key, "hl.pack.stale");
  assert.equal(packBadge({ affects_employment: true, delivered: true, stale: false }).key, "hl.pack.ok");
});

test("keys fall back to a neutral one for an unknown value (never a raw code on screen)", () => {
  assert.equal(envelopeKey({ status: "signed" }), "hl.s.st.signed");
  assert.equal(envelopeKey({ status: "weird" }), "hl.s.st.other");
  assert.equal(findingKey("bank_change"), "hl.f.bank_change");
  assert.equal(findingKey("x"), "hl.f.other");
  assert.equal(caseTypeKey("litigation"), "hl.k.type.litigation");
  assert.equal(caseTypeKey("harassment"), "hl.k.type.other");
  assert.equal(deniedKey(404), "hl.denied.404");
  assert.equal(deniedKey(500), "");
});

test("pickers: people once each by name, never the raw id", () => {
  const a = { user_id: "u2", name: "Beatriz" }, b = { user_id: "u1", name: "Andrés" };
  const ps = peopleOf([{ leads: [a], members: [b] }, { leads: [], members: [a] }]);
  assert.deepEqual(ps.map((p) => p.name), ["Andrés", "Beatriz"]);
  assert.equal(nameOf(ps, "u2", "—"), "Beatriz");
  assert.equal(nameOf(ps, "nope", "—"), "—");
});

test("Legal and RR. HH. departments are recognised", () => {
  for (const n of ["Legal", "RR. HH.", "RRHH", "Recursos Humanos", "Jurídico", "Human Resources", "Finanzas › Legal"]) assert.ok(isHrLegalOffice(n), n);
  for (const n of ["Ventas", "Contabilidad", "Legalidad fiscal", "Chrome"]) assert.ok(!isHrLegalOffice(n), n);
});

test("every hl.* key the logic can name exists in es, en and pt", () => {
  const files = ["es", "en", "pt"].map((l) => JSON.parse(fs.readFileSync(new URL(`./i18n/${l}.json`, import.meta.url), "utf8")));
  const keys = [
    ...["investigation", "litigation", "other"].map((k) => `hl.k.type.${k}`),
    ...["draft", "sent", "signed", "declined", "expired", "failed", "other"].map((k) => `hl.s.st.${k}`),
    ...["duplicate_employee", "shared_account", "bad_account", "no_account", "no_deductions", "net_mismatch", "below_minimum", "salary_change_no_record",
      "salary_jump", "bank_change", "new_employee", "missing_employee", "other"].map((k) => `hl.f.${k}`),
    ...["parties", "start", "end", "notice", "auto_renew", "other"].map((k) => `hl.missing.${k}`),
    "hl.notice.none", "hl.notice.today", "hl.notice.left1", "hl.notice.left", "hl.notice.past1", "hl.notice.past",
    "hl.pack.none", "hl.pack.stale", "hl.pack.ok", "hl.pack.blocks", "hl.pack.missing", "hl.denied.403", "hl.denied.404", "hl.p.sum.none", "hl.p.sum.open",
  ];
  for (const f of files) for (const k of keys) assert.ok(typeof f[k] === "string" && f[k], `missing ${k}`);
});
