// Unit tests of the data inbox helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import { curlExamples, driveHref, emailUrlOf, emailWebhookUrl, fmtBytes, parseSenders, pushUrlOf, validateEmail, validateInbox } from "./dataInboxLogic.ts";

const ib = { push_url: "", push_path: "/api/v1/inbox/ibx_1" };

test("the push URL prefers the server's, then an absolute API URL, then the page origin", () => {
  assert.equal(pushUrlOf({ ...ib, push_url: "https://api.example.com/api/v1/inbox/ibx_1" }, "/api/v1", "https://x"), "https://api.example.com/api/v1/inbox/ibx_1");
  assert.equal(pushUrlOf(ib, "http://localhost:8080/api/v1/", "http://localhost:3000"), "http://localhost:8080/api/v1/inbox/ibx_1");
  assert.equal(pushUrlOf(ib, "/api/v1", "https://app.example.com/"), "https://app.example.com/api/v1/inbox/ibx_1");
});

test("curl examples carry the token only in the Authorization header", () => {
  const ex = curlExamples("https://a/api/v1/inbox/ibx_1", "aiwi_secret");
  for (const s of [ex.json, ex.csv, ex.file]) {
    assert.match(s, /-H "Authorization: Bearer aiwi_secret"/);
    assert.doesNotMatch(s, /\?token=|inbox\/ibx_1[^"]*aiwi_secret/);
  }
  assert.match(ex.json, /Content-Type: application\/json/);
  assert.match(ex.csv, /Content-Type: text\/csv/);
  assert.match(ex.file, /-F "file=@/);
});

test("form validation", () => {
  const ok = { name: "ERP", folder: "", allowed: ["json"], maxMb: 5 };
  assert.deepEqual(validateInbox(ok), []);
  assert.deepEqual(validateInbox({ ...ok, name: "  " }), ["name_required"]);
  assert.deepEqual(validateInbox({ ...ok, name: "x".repeat(81) }), ["name_too_long"]);
  assert.deepEqual(validateInbox({ ...ok, allowed: [] }), ["kinds_required"]);
  assert.deepEqual(validateInbox({ ...ok, maxMb: 26 }), ["max_size"]);
  assert.deepEqual(validateInbox({ ...ok, maxMb: 0 }), ["max_size"]);
  assert.deepEqual(validateInbox({ ...ok, folder: "/Shared/../Private" }), ["folder"]);
});

test("sizes and drive links", () => {
  assert.equal(fmtBytes(512), "512 B");
  assert.equal(fmtBytes(1536), "1.5 KB");
  assert.equal(fmtBytes(5 << 20), "5.0 MB");
  assert.equal(driveHref("/Shared/Imports/a b.json"), "/files?path=%2FShared%2FImports%2Fa%20b.json");
});

test("trigger validation only applies when the trigger is on", () => {
  const ok = { name: "ERP", folder: "", allowed: ["json"], maxMb: 5 };
  assert.deepEqual(validateInbox({ ...ok, trigger: { enabled: false, instruction: "", maxPerHour: 20 } }), []);
  assert.deepEqual(validateInbox({ ...ok, trigger: { enabled: true, instruction: "  ", maxPerHour: 20 } }), ["instruction_required"]);
  assert.deepEqual(validateInbox({ ...ok, trigger: { enabled: true, instruction: "x".repeat(2001), maxPerHour: 20 } }), ["instruction_too_long"]);
  assert.deepEqual(validateInbox({ ...ok, trigger: { enabled: true, instruction: "Clasifica este lead", maxPerHour: 21 } }), ["trigger_rate"]);
  assert.deepEqual(validateInbox({ ...ok, trigger: { enabled: true, instruction: "Clasifica este lead", maxPerHour: 5 } }), []);
});

test("the email webhook URL carries the token as the Basic password, never in the query", () => {
  const url = emailUrlOf({ email_url: "", email_path: "/api/v1/inbox/ibx_1/email", push_url: "", push_path: "/api/v1/inbox/ibx_1" }, "/api/v1", "https://app.example.com/");
  assert.equal(url, "https://app.example.com/api/v1/inbox/ibx_1/email");
  assert.equal(emailUrlOf({ email_url: "https://api.x.io/api/v1/inbox/i/email", email_path: "", push_url: "", push_path: "" }, "/api/v1", ""), "https://api.x.io/api/v1/inbox/i/email");
  const full = emailWebhookUrl(url, "aiwi_abc-DEF_1");
  assert.equal(full, "https://inbound:aiwi_abc-DEF_1@app.example.com/api/v1/inbox/ibx_1/email");
  assert.doesNotMatch(full, /\?/);
});

test("the sender allowlist accepts addresses and domains, normalizes and reports what is not valid", () => {
  const r = parseSenders("Ana@Acme.com, globex.com; @initech.io\nana@acme.com not-an-address");
  assert.deepEqual(r.entries, ["ana@acme.com", "@globex.com", "@initech.io"]);
  assert.deepEqual(r.invalid, ["not-an-address"]);
  assert.deepEqual(parseSenders("").entries, []);
});

test("email form validation: bad senders, signing key only for Mailgun", () => {
  assert.deepEqual(validateEmail({ provider: "auto", senders: "", signingKey: "" }), []);
  assert.deepEqual(validateEmail({ provider: "postmark", senders: "ok@x.com, bad", signingKey: "" }), ["sender_invalid"]);
  assert.deepEqual(validateEmail({ provider: "postmark", senders: "", signingKey: "key-12345678" }), ["signing_key_provider"]);
  assert.deepEqual(validateEmail({ provider: "mailgun", senders: "", signingKey: "short" }), ["signing_key_short"]);
  assert.deepEqual(validateEmail({ provider: "mailgun", senders: "", signingKey: "key-12345678" }), []);
});
