// Unit tests of the data-reason translator (run: npm run test:unit).
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";
import { reasonParts, looksTechnical, phraseFor, REASON_PHRASE_IDS } from "./errorsCore.ts";

const cat = (l) => JSON.parse(fs.readFileSync(new URL(`./i18n/${l}.json`, import.meta.url), "utf8"));
const CATS = { es: cat("es"), en: cat("en"), pt: cat("pt") };
const CONTRACT = ["provider_auth", "provider_no_balance", "provider_model_not_found", "no_allowed_provider", "provider_rate_limited", "provider_unavailable",
  "provider_content_blocked", "model_timeout", "model_bad_output", "all_providers_failed", "internal", "call_budget_exceeded", "runtime_unavailable"];

test("every contract code has a phrase in es, en and pt", () => {
  for (const l of ["es", "en", "pt"]) {
    for (const c of CONTRACT) {
      for (const ks of ["", "own", "platform"]) {
        const out = reasonParts({ code: c, key_source: ks });
        assert.equal(out.kind, "key", `${c}/${ks}`);
        assert.ok(CATS[l][out.key], `${l}: ${out.key}`);
      }
    }
    for (const id of REASON_PHRASE_IDS) assert.ok(CATS[l][`err.c.${id}`], `${l}: err.c.${id}`);
  }
});

test("provider_auth speaks by who owns the key", () => {
  assert.equal(reasonParts({ code: "provider_auth", key_source: "own" }).key, "err.c.provider_auth_own");
  assert.equal(reasonParts({ code: "provider_auth", key_source: "platform" }).key, "err.c.provider_auth_platform");
  assert.equal(reasonParts({ code: "provider_auth" }).key, "err.c.provider_auth");
  assert.equal(reasonParts({ code: "provider_no_balance", key_source: "platform" }).key, "err.c.provider_auth_platform");
  assert.equal(reasonParts({ code: "provider_no_balance", key_source: "own" }).key, "err.c.no_balance");
  assert.match(CATS.es["err.c.provider_auth_own"], /Ajustes → Modelo de IA/);
  assert.match(CATS.es["err.c.provider_auth_platform"], /de nuestra parte/);
});

test("all_providers_failed reads as provider_unavailable", () => {
  assert.equal(phraseFor("all_providers_failed"), "provider_unavailable");
});

test("a known code wins over the text", () => {
  const o = reasonParts({ code: "model_timeout", text: "algo que dijo el servidor" });
  assert.equal(o.key, "err.c.model_timeout");
});

test("prose without a code is kept", () => {
  assert.deepEqual(reasonParts({ text: "El cliente pidió cambiar la fecha." }), { kind: "text", text: "El cliente pidió cambiar la fecha." });
  assert.deepEqual(reasonParts({ code: "weird_new_code", text: "Ya no hay stock de ese producto." }), { kind: "text", text: "Ya no hay stock de ese producto." });
});

test("technical text becomes the generic phrase with the reference", () => {
  const raw = [
    'agent-runtime no disponible (run-task): runtime /v1/run-task: status 502: {"detail":{"code":"all_providers_failed"}}',
    "status 429 too many", "status 500", '{"detail": "x"}', "Traceback (most recent call last)", "pq: SQLSTATE 23505",
    "Post http://agent-runtime:8000/v1/x: dial tcp 10.0.0.2:8000: connect: connection refused", "unexpected EOF", "openai.AuthenticationError: bad key",
    "ValueError", "RuntimeException thrown", "https://api.openai.com/v1/chat", "Error: runtime_unavailable", "Error: status 502", "engine error: boom",
  ];
  for (const text of raw) {
    assert.ok(looksTechnical(text), text);
    const o = reasonParts({ text, ref: "ab12" });
    assert.equal(o.kind, "key", text);
    assert.equal(o.key, "err.c.internal");
    assert.equal(o.ref, "ab12");
  }
});

test("prose that starts with Error: but is plain stays", () => {
  assert.ok(!looksTechnical("Error: no se pudo leer el archivo del cliente"));
  assert.ok(!looksTechnical("No se pudo enviar el correo"));
});

test("nothing at all is the generic phrase", () => {
  assert.equal(reasonParts({}).key, "err.c.internal");
  assert.equal(reasonParts({ code: "mystery" }).key, "err.c.internal");
});

test("a bare code in the text field is read as a code, never shown", () => {
  assert.equal(reasonParts({ text: "model_timeout" }).key, "err.c.model_timeout");
  assert.equal(reasonParts({ text: "some_new_code" }).key, "err.c.internal");
});
