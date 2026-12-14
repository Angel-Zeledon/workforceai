// Unit tests of the exact-sources / review-signals / plain-trace helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  figuresLine, hasTechnical, highlightParts, locatePath, methodDownloadPath, placeOf, placeText, reasonKey, signalsState, sortedSignals, stepText, waitedText,
} from "./answerSourcesLogic.ts";

test("a place is told as a page, a cell of a sheet or a slide, and a scan says so", () => {
  assert.deepEqual(placeOf({ page: 7 }), { kind: "page", page: 7, ocr: false });
  assert.deepEqual(placeText(placeOf({ page: 7, from_ocr: true })), { key: "answerSources.place.pageScan", params: { page: 7 } });
  assert.deepEqual(placeText(placeOf({ sheet: "Ventas", range: "B12" })), { key: "answerSources.place.cell", params: { sheet: "Ventas", range: "B12" } });
  assert.equal(placeText(placeOf({ sheet: "Ventas", range: "B2:C4" })).key, "answerSources.place.range");
  assert.equal(placeText(placeOf({ slide: 3 })).key, "answerSources.place.slide");
  // a sheet without a range, or nothing: the file only
  assert.equal(placeOf({ sheet: "Ventas" }).kind, "file");
  assert.equal(placeOf(null).kind, "file");
  assert.equal(placeText(placeOf({})), null);
});

test("the viewer link names the file, its version, the place and the quote; no file or no place gives no link", () => {
  assert.equal(locatePath({ file_id: "f 1", version: 3, page: 7 }, "$48,500"), "/drive/files/f%201/locate?version=3&page=7&quote=%2448%2C500");
  assert.equal(locatePath({ file_id: "f1", sheet: "Ventas", range: "B12" }), "/drive/files/f1/locate?sheet=Ventas&range=B12");
  assert.equal(locatePath({ file_id: "f1", slide: 2 }), "/drive/files/f1/locate?slide=2");
  assert.equal(locatePath({ page: 7 }), null);
  assert.equal(locatePath({ file_id: "f1" }), null);
  assert.equal(locatePath(undefined), null);
  assert.ok(locatePath({ file_id: "f1", page: 1 }, "x".repeat(900)).length < 400, "a long quote is cut");
});

test("highlights cut by characters, never beyond the text, never overlapping", () => {
  assert.deepEqual(highlightParts("El total es $48,500 hoy", [{ start: 12, end: 19 }]), [
    { text: "El total es ", hit: false }, { text: "$48,500", hit: true }, { text: " hoy", hit: false }]);
  assert.deepEqual(highlightParts("abc", [{ start: 2, end: 99 }]), [{ text: "abc", hit: false }]);
  assert.deepEqual(highlightParts("abc", undefined), [{ text: "abc", hit: false }]);
  assert.deepEqual(highlightParts("abcdef", [{ start: 1, end: 4 }, { start: 2, end: 3 }]).map((p) => p.text), ["a", "bcd", "ef"]);
  // accents and emoji count as one character each
  assert.deepEqual(highlightParts("añ😀b", [{ start: 2, end: 3 }]).filter((p) => p.hit).map((p) => p.text), ["😀"]);
});

test("review signals: unsupported figures come first and the banner follows the backend", () => {
  const items = [{ value: "a", status: "sourced" }, { value: "b", status: "unsupported" }, { value: "c", status: "calculated" }, { value: "d", status: "unsupported" }];
  assert.deepEqual(sortedSignals(items).map((s) => s.value), ["b", "d", "c", "a"]);
  assert.equal(signalsState({ items, sourced: 1, calculated: 1, unsupported: 2, banner: true }), "banner");
  assert.equal(signalsState({ items: [items[0]], sourced: 1, calculated: 0, unsupported: 0, banner: false }), "ok");
  assert.equal(signalsState({ items: [], sourced: 0, calculated: 0, unsupported: 0, banner: false }), "none");
  assert.equal(signalsState(null), "none");
  assert.equal(signalsState({ items: [items[1]], sourced: 0, calculated: 0, unsupported: 1, banner: false }), "banner", "an unsupported count is never hidden");
  assert.equal(reasonKey("location_mismatch"), "answerSources.reason.locationMismatch");
  assert.equal(reasonKey("document_expired"), "answerSources.reason.expired");
  assert.equal(reasonKey("something_new"), "answerSources.reason.other", "an unknown code gets the generic sentence, never the code");
});

test("plain steps pick a sentence by kind and never print a code", () => {
  const names = (id) => ({ ana: "Ana", leo: "Leo" })[id] ?? id;
  assert.equal(stepText({ n: 1, at: "", kind: "read", what: "file", version: 3, subject: "octubre.xlsx", origin: "platform" }, names).key, "plainTrace.read.file");
  assert.equal(stepText({ n: 1, at: "", kind: "read", what: "file", subject: "a.pdf", origin: "platform" }, names).key, "plainTrace.read.fileNoVersion");
  assert.equal(stepText({ n: 1, at: "", kind: "search", what: "conn", items: 4, subject: "email x", origin: "platform" }, names).key, "plainTrace.search.connItems");
  assert.equal(stepText({ n: 1, at: "", kind: "approval", status: "approved", by: ["Marta"], origin: "platform" }, names).key, "plainTrace.approval.approved");
  assert.equal(stepText({ n: 1, at: "", kind: "approval", status: "escalated", by: [], origin: "platform" }, names).key, "plainTrace.approval.pending");
  assert.equal(stepText({ n: 1, at: "", kind: "send", status: "rejected", subject: "x", origin: "platform" }, names).key, "plainTrace.sendRejected");
  assert.equal(stepText({ n: 1, at: "", kind: "handoff", agent: "leo", from: "ana", origin: "platform" }, names).params.from, "Ana");
  assert.equal(stepText({ n: 1, at: "", kind: "calculate", origin: "platform" }, names).key, "plainTrace.calculateGeneric");
  assert.equal(stepText({ n: 1, at: "", kind: "nuevo_tipo", origin: "platform" }, names).key, "plainTrace.other");
  assert.deepEqual(figuresLine({ n: 1, at: "", kind: "answer", origin: "platform", sourced: 2, unsupported: 1 }), { sourced: 2, calculated: 0, unsupported: 1 });
  assert.equal(figuresLine({ n: 1, at: "", kind: "answer", origin: "platform" }), null);
});

test("waiting time and technical detail", () => {
  assert.equal(waitedText(20_000), null);
  assert.deepEqual(waitedText(20 * 60_000), { unit: "min", n: 20 });
  assert.deepEqual(waitedText(5_400_000), { unit: "h", n: 1.5 });
  assert.equal(hasTechnical({ n: 1, at: "", kind: "x", origin: "platform", technical: { task_id: "t" } }), false, "a task id alone is not worth a fold");
  assert.equal(hasTechnical({ n: 1, at: "", kind: "x", origin: "platform", technical: { model: "m" } }), true);
});

test("the workbook download asks for the xlsx, with a version when there is one", () => {
  assert.equal(methodDownloadPath("a/1"), "/artifacts/a%2F1/export?format=xlsx");
  assert.equal(methodDownloadPath("a1", 4), "/artifacts/a1/export?format=xlsx&version=4");
});
