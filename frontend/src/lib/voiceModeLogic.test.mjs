// Voice mode logic: commands the screen understands by itself, yes/no to a confirmation, the short spoken summary, voices,
// preferences and the echo filter (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_VOICE_PREFS, answerYesNo, isEcho, langTag, localIntent, nextOrb, normalizeVoicePrefs, pickVoice, plainSpeech, spokenSummary, voiceAvailable,
} from "./voiceModeLogic.ts";

test("local commands in three languages", () => {
  for (const u of ["Deshaz eso", "deshacer", "undo", "undo that", "Desfazer", "desfaz isso"]) assert.equal(localIntent(u), "undo", u);
  for (const u of ["Terminar", "listo, gracias", "adiós", "finish", "bye", "Encerrar", "tchau"]) assert.equal(localIntent(u), "finish", u);
  for (const u of ["para", "cállate", "stop", "silencio", "pare"]) assert.equal(localIntent(u), "stop", u);
  for (const u of ["repite", "say that again", "de novo"]) assert.equal(localIntent(u), "repeat", u);
  for (const u of ["abre aprobaciones", "cuánto gasté", "no entiendo", "para qué sirve el presupuesto", "stop the payment run of marzo"]) assert.equal(localIntent(u), "none", u);
});

test("only a clear yes or no answers a confirmation", () => {
  for (const u of ["sí", "Sí, confírmalo", "dale", "ok", "yes", "go ahead", "sim", "confirme"]) assert.equal(answerYesNo(u), "yes", u);
  for (const u of ["no", "cancela", "mejor no", "cancel", "não", "melhor não"]) assert.equal(answerYesNo(u), "no", u);
  for (const u of ["tal vez", "no sé", "sí pero cambia el monto", "qué hora es", ""]) assert.equal(answerYesNo(u), null, u);
});

test("what is read aloud is plain speech", () => {
  assert.equal(plainSpeech("## Resumen\n**Ventas** subieron [aquí](https://x.com/a) a `12 %`.\n- uno\n- dos"), "Resumen Ventas subieron aquí a 12 %. uno dos");
  assert.equal(plainSpeech("```js\nconsole.log(1)\n```Listo"), "Listo");
  assert.ok(!plainSpeech("mira https://example.com/algo/muy/largo ahora").includes("http"));
});

test("a long answer is summarized in its first sentences and says there is more on screen", () => {
  const short = spokenSummary("Tienes dos aprobaciones pendientes.");
  assert.deepEqual(short, { spoken: "Tienes dos aprobaciones pendientes.", more: false });
  const long = "Las ventas de marzo fueron de 120 mil pesos. Subieron un 8 por ciento contra febrero. " + "El detalle por cliente es muy largo y no se lee en voz alta. ".repeat(10);
  const s = spokenSummary(long, 140);
  assert.equal(s.more, true);
  assert.ok(s.spoken.length <= 141);
  assert.ok(s.spoken.startsWith("Las ventas de marzo fueron de 120 mil pesos."));
  assert.ok(!s.spoken.includes("detalle por cliente") || s.spoken.length <= 141);
  assert.equal(spokenSummary("").spoken, "");
  assert.equal(spokenSummary("| a | b |\n| 1 | 2 |").more, true, "a table stays on screen");
});

test("language tags and voice choice: local voices first, the preferred one when it exists", () => {
  assert.equal(langTag("pt"), "pt-BR");
  assert.equal(langTag("xx"), "es-MX");
  const voices = [
    { name: "Cloud ES", lang: "es-ES", localService: false },
    { name: "Local ES-MX", lang: "es-MX", localService: true },
    { name: "Local ES", lang: "es_ES", localService: true },
    { name: "Local EN", lang: "en-US", localService: true },
  ];
  assert.equal(pickVoice(voices, "es-MX").name, "Local ES-MX");
  assert.equal(pickVoice(voices, "es-AR").localService, true); // same language, a local one beats a cloud one
  assert.equal(pickVoice(voices, "es-MX", "Cloud ES").name, "Cloud ES");
  assert.equal(pickVoice(voices, "pt-BR"), null);
});

test("preferences are normalized and bounded", () => {
  assert.deepEqual(normalizeVoicePrefs(null), DEFAULT_VOICE_PREFS);
  assert.deepEqual(normalizeVoicePrefs({ speak: false, lang: "pt", voice: "x".repeat(500), hint: "yes", platformVoice: true }), { speak: false, voice: "x".repeat(120), lang: "pt", hint: true, platformVoice: true });
  assert.equal(normalizeVoicePrefs({ lang: "fr" }).lang, "");
});

test("the orb moves calmly between its states", () => {
  assert.equal(nextOrb("idle", "heard"), "listening");
  assert.equal(nextOrb("listening", "sent"), "thinking");
  assert.equal(nextOrb("thinking", "answered"), "speaking");
  assert.equal(nextOrb("speaking", "interrupted"), "listening");
  assert.equal(nextOrb("speaking", "spoken"), "idle");
  assert.equal(nextOrb("thinking", "planRunning"), "acting");
  assert.equal(nextOrb("acting", "planDone"), "idle");
  assert.equal(nextOrb("thinking", "error"), "idle");
});

test("the voice button needs the company's yes and some way to listen", () => {
  const on = { enabled: true, dictation: { device: true, server: false } };
  assert.equal(voiceAvailable(on, true), true);
  assert.equal(voiceAvailable(on, false), false, "no browser recognition and no platform transcription: no button");
  assert.equal(voiceAvailable({ enabled: true, dictation: { device: true, server: true } }, false), true);
  assert.equal(voiceAvailable({ enabled: false, dictation: { device: true, server: true } }, true), false, "the company turned voice off");
  assert.equal(voiceAvailable(null, true), false);
});

test("the device's own voice is not mistaken for the person interrupting", () => {
  const spoken = "Tienes dos aprobaciones pendientes de Contabilidad y una de Compras";
  assert.equal(isEcho("dos aprobaciones pendientes", spoken), true);
  assert.equal(isEcho("para por favor", spoken), false);
  assert.equal(isEcho("ve a mi departamento", spoken), false);
  assert.equal(isEcho("", spoken), true);
});
