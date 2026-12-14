import test from "node:test";
import assert from "node:assert/strict";
import { tradeOf, resolveSection, SECTIONS, pesos, tone, flagReady, flagNeedsNote, sortFlags, checklistFromSop, checklistFromTemplate, sopUsable, inspectionComplete, inspectionBody, photoOf } from "./tradesLogic.ts";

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

test("a flag set aside or escalated needs a reason; reviewed does not; open ones come first", () => {
  assert.equal(flagNeedsNote("reviewed"), false);
  assert.ok(flagReady("reviewed", ""));
  assert.ok(!flagReady("dismissed", " "));
  assert.ok(!flagReady("escalated", "ab"));
  assert.ok(flagReady("escalated", "pago repetido"));
  assert.ok(!flagReady("deleted", "motivo largo"));
  assert.deepEqual(sortFlags([{ index: 0, status: "reviewed" }, { index: 1, status: "open" }, { index: 2, status: "escalated" }]).map((f) => f.index), [1, 2, 0]);
});

test("a checklist comes from a template or from a procedure, and an expired procedure is not offered", () => {
  const items = checklistFromTemplate("forklift", (k) => k);
  assert.equal(items.length, 5);
  assert.equal(items[0].text, "tr.tpl.forklift.1");
  assert.ok(items[0].critical && !items[2].critical);
  const c = checklistFromSop([{ n: 1, text: "Cerrar válvula", check: "manómetro en 0", safety: true }, { n: 2, text: " " }, { n: 3, text: "Avisar" }]);
  assert.deepEqual(c, [{ text: "Cerrar válvula (manómetro en 0)", critical: true }, { text: "Avisar", critical: false }]);
  assert.ok(sopUsable({ status: "published", validity: "current" }));
  assert.ok(!sopUsable({ status: "published", validity: "expired" }));
  assert.ok(!sopUsable({ status: "draft" }));
});

test("an inspection is complete when every item is answered and a failure has its note", () => {
  const items = [{ id: "a" }, { id: "b" }];
  assert.ok(!inspectionComplete(items, { a: { result: "ok", note: "" } }));
  assert.ok(!inspectionComplete(items, { a: { result: "ok", note: "" }, b: { result: "fail", note: "" } }));
  const ans = { a: { result: "ok", note: "" }, b: { result: "fail", note: "fuga visible" } };
  assert.ok(inspectionComplete(items, ans));
  const b = inspectionBody("c1", " Planta ", "2026-12-13", items, ans, true, "u1");
  assert.equal(b.site_office_id, "");
  assert.equal(b.place, "Planta");
  assert.equal(b.owner_id, "u1");
  assert.equal(inspectionBody("c1", "x", "d", items, ans, false, "u1").owner_id, "");
});

test("the incident form leaves its department empty (the server fills it) and carries the photo and its text", () => {
  const inc = SECTIONS.quality.find((s) => s.key === "incidents").create;
  const b = inc.build({ type: "accident", occurred_on: "2026-12-13", location: "Andén", description: "x", photo: { path: "/Incidentes/a.jpg", text: " lote 7 " } }, "o1");
  assert.equal(b.site_office_id, "");
  assert.deepEqual(b.photos, ["/Incidentes/a.jpg"]);
  assert.equal(b.photo_text, "lote 7");
  assert.deepEqual(inc.build({}, "o1").photos, []);
  assert.deepEqual(photoOf(undefined), { path: "", text: "", reason: "" });
  for (const t of inc.fields.find((f) => f.name === "type").options) assert.ok(["accident", "near_miss", "unsafe_condition", "environmental"].includes(t));
});
