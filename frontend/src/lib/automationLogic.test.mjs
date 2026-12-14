import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  whenParts, taskState, canEditTask, weekdayKey, fieldErrorKey, fieldErrorsOf, missingRequired, syncFields, runStatusKey, issueKey, failKey,
  looksRecurring, voiceReasonKey, chooseDictation, detectOnDevice, pickAudioMime, FIELD_ERRORS, ISSUES, FAIL_REASONS, VOICE_REASONS, FIELD_TYPES, EXTRACTION_TYPES,
} from "./automationLogic.ts";

const here = (p) => new URL(p, import.meta.url);
const CATS = Object.fromEntries(["es", "en", "pt"].map((l) => [l, JSON.parse(readFileSync(here(`./i18n/${l}.json`), "utf8"))]));
const everyLang = (key) => { for (const l of Object.keys(CATS)) assert.ok(CATS[l][key], `${l}: ${key}`); };
const goConsts = (file, re) => [...readFileSync(here(`../../../backend/internal/${file}`), "utf8").matchAll(re)].map((m) => m[1]);

test("every way a schedule is worded exists in es/en/pt", () => {
  for (const k of ["hourly", "daily", "weekdays", "weekly", "monthly"]) everyLang(whenParts({ kind: k, weekdays: [1], day: 5, hour: 9, minute: 0 }).key);
  everyLang(whenParts({ kind: "weekly", weekdays: [1, 3], hour: 9, minute: 0 }).key);
  for (let d = 0; d < 7; d++) everyLang(weekdayKey(d));
  assert.deepEqual(whenParts({ kind: "weekdays", hour: 7, minute: 5 }), { key: "auto.when.weekdays", vars: { time: "07:05" } });
});

test("a task is running, paused, or stopped because its owner left", () => {
  assert.equal(taskState({ enabled: true }), "running");
  assert.equal(taskState({ enabled: false, paused_reason: "leader" }), "paused");
  assert.equal(taskState({ enabled: false, paused_reason: "owner_left" }), "stopped");
  assert.equal(canEditTask({ mine: true, paused_reason: "owner_left" }), false);
  assert.equal(canEditTask({ mine: false }), false);
  for (const s of ["running", "paused", "stopped"]) everyLang(`auto.tasks.state.${s}`);
});

test("every error, status and reason the backend can send has a sentence in every language", () => {
  const codes = goConsts("requestlib/forms.go", /Code string `json:"code"` \/\/ ([a-z_ |]+)/g)[0].split("|").map((x) => x.trim());
  for (const c of codes) { assert.ok(FIELD_ERRORS.includes(c), `field error ${c}`); everyLang(fieldErrorKey(c)); }
  everyLang(fieldErrorKey("whatever"));
  const issues = goConsts("extractions/extractions.go", /Issue\w+\s*=\s*"([a-z_]+)"/g);
  assert.ok(issues.length >= 5);
  for (const i of issues) { assert.ok(ISSUES.includes(i), `issue ${i}`); everyLang(issueKey(i)); }
  everyLang(issueKey("x"));
  const reasons = goConsts("extractions/extractions.go", /Reason\w+\s+=\s*"([a-z_]+)"/g);
  for (const r of reasons) { assert.ok(FAIL_REASONS.includes(r), `fail reason ${r}`); everyLang(failKey(r)); }
  everyLang(failKey(undefined));
  for (const s of ["queued", "running", "ok", "review", "failed", "rejected", "nope"]) everyLang(runStatusKey(s));
  const voice = goConsts("voice/voice.go", /Reason\w+\s+=\s*"([a-z_]+)"/g);
  assert.ok(voice.length >= 5);
  const ui = voice.map((r) => (r === "kill_switch" ? r : r));
  for (const r of ui) { assert.ok(VOICE_REASONS.includes(r), `voice reason ${r}`); everyLang(voiceReasonKey(r)); }
  everyLang(voiceReasonKey(undefined));
  for (const t of FIELD_TYPES) everyLang(`auto.fb.type.${t}`);
  for (const t of EXTRACTION_TYPES) everyLang(`auto.ex.type.${t}`);
});

test("field errors come from the body of a refused fill", () => {
  const e = fieldErrorsOf({ fields: { monto: { code: "not_number", help: "Solo números" }, x: {} } });
  assert.equal(e.monto.code, "not_number");
  assert.equal(e.monto.help, "Solo números");
  assert.equal(e.x.code, "invalid");
  assert.deepEqual(fieldErrorsOf(null), {});
});

test("the form follows the blanks of the text and waits for the required answers", () => {
  const fs = syncFields("Informe de {{cliente}} por {{monto}} y {{cliente}}", [{ name: "monto", label: "Monto", type: "number", required: true }, { name: "viejo", label: "x", type: "text" }]);
  assert.deepEqual(fs.map((f) => f.name), ["cliente", "monto"]);
  assert.equal(fs[1].type, "number");
  assert.deepEqual(missingRequired(fs, { cliente: " ", monto: "5" }), ["cliente"]);
  assert.deepEqual(missingRequired([{ name: "a", label: "a", type: "text", required: true, default: "x" }], {}), []);
});

test("dictation: on the device when the browser does it there, the platform only when allowed, otherwise off", () => {
  assert.equal(chooseDictation(true, null), "device");
  assert.equal(chooseDictation(true, { device: true, server: false, reason: "zero_retention" }), "device");
  assert.equal(chooseDictation(false, { device: true, server: true }), "server");
  assert.equal(chooseDictation(false, { device: true, server: false, reason: "zero_retention" }), "blocked");
  assert.equal(chooseDictation(false, null), "blocked");
});

test("only a positive answer of the browser counts as on-device recognition", async () => {
  assert.equal(await detectOnDevice("es-MX", undefined), false);
  assert.equal(await detectOnDevice("es-MX", {}), false);
  const mk = (ans) => { function SR() {} SR.prototype.processLocally = false; SR.available = async () => ans; return { SpeechRecognition: SR }; };
  assert.equal(await detectOnDevice("es-MX", mk("available")), true);
  assert.equal(await detectOnDevice("es-MX", mk("downloadable")), false);
  assert.equal(await detectOnDevice("es-MX", mk("unavailable")), false);
  const noLocal = (() => { function SR() {} SR.available = async () => "available"; return { webkitSpeechRecognition: SR }; })();
  assert.equal(await detectOnDevice("es-MX", noLocal), false); // a recognizer that cannot run locally never counts
  const boom = (() => { function SR() {} SR.prototype.processLocally = false; SR.available = async () => { throw new Error("x"); }; return { SpeechRecognition: SR }; })();
  assert.equal(await detectOnDevice("es-MX", boom), false);
  assert.equal(pickAudioMime((m) => m === "audio/webm"), "audio/webm");
  assert.equal(pickAudioMime(() => false), "");
});

test("looksRecurring: only sentences that repeat reach the server", () => {
  assert.equal(looksRecurring("cada lunes a las 9 mándame el resumen de ventas"), true);
  assert.equal(looksRecurring("every Friday send me the report"), true);
  assert.equal(looksRecurring("toda segunda me envie o resumo"), true);
  assert.equal(looksRecurring("resume este contrato"), false);
  assert.equal(looksRecurring("hola"), false);
});
