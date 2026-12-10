// Unit tests of the chat privacy helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { noticeKeys, viaKey, normCountry, canSaveRule, sortRules, isSuppressed, parseMinGroup } from "./chatPrivacyLogic.ts";

test("the employee always reads that the leader does not read their chats", () => {
  assert.deepEqual(noticeKeys({ readable: false, readers: [], reads_shown: false }), ["chatpriv.none", "chatpriv.leader"]);
  assert.deepEqual(noticeKeys({ readable: true, readers: ["compliance"], reads_shown: true }), ["chatpriv.readable", "chatpriv.leader", "chatpriv.reads.shown"]);
  assert.deepEqual(noticeKeys({ readable: true, readers: ["compliance"], reads_shown: false }), ["chatpriv.readable", "chatpriv.leader", "chatpriv.reads.hidden"]);
});

test("viaKey names what read the chats", () => {
  assert.equal(viaKey("compliance.export"), "chatpriv.via.export");
  assert.equal(viaKey("exceptional_access:xa-1"), "chatpriv.via.access");
  assert.equal(viaKey("compliance.search"), "chatpriv.via.search");
  assert.equal(viaKey("anything"), "chatpriv.via.search");
});

test("normCountry accepts two letters or * and nothing else", () => {
  assert.equal(normCountry(" mx "), "MX");
  assert.equal(normCountry("*"), "*");
  assert.equal(normCountry("Mexico"), "");
  assert.equal(normCountry("M"), "");
  assert.equal(normCountry("1A"), "");
});

test("a rule that allows reading needs a legal basis of a real length", () => {
  assert.equal(canSaveRule("DE", "none", ""), true);
  assert.equal(canSaveRule("DE", "legal_basis", ""), false);
  assert.equal(canSaveRule("DE", "legal_basis", "corto"), false);
  assert.equal(canSaveRule("DE", "legal_basis", "convenio con el comité de empresa"), true);
  assert.equal(canSaveRule("Alemania", "none", ""), false);
  assert.equal(canSaveRule("*", "legal_basis", "política aceptada al ingresar"), true);
  assert.equal(canSaveRule("MX", "todo", "política aceptada al ingresar"), false);
  assert.equal(canSaveRule("MX", "legal_basis", "x".repeat(601)), false);
});

test("sortRules puts the default first", () => {
  const r = (country) => ({ country, mode: "none", legal_basis: "", notify_employee: false });
  assert.deepEqual(sortRules([r("MX"), r("*"), r("DE")]).map((x) => x.country), ["*", "DE", "MX"]);
});

test("a small department shows no figures", () => {
  assert.equal(isSuppressed({ suppressed: true }), true);
  assert.equal(isSuppressed({}), false);
  assert.equal(parseMinGroup("5"), 5);
  assert.equal(parseMinGroup("4"), null);
  assert.equal(parseMinGroup("51"), null);
  assert.equal(parseMinGroup("7.5"), null);
});
