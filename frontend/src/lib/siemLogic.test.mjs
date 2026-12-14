import test from "node:test";
import assert from "node:assert/strict";
import { readSink, readSiem, lagParts, sinkTone, brokenKey, failKey, formProblems, createBody, emptyForm } from "./siemLogic.ts";

test("readSink survives odd input and never shows an unknown state", () => {
  const s = readSink({ id: 1, kind: "x", pii: "y", status: "weird", lag_seconds: "9" });
  assert.equal(s.kind, "webhook");
  assert.equal(s.pii, "mask");
  assert.equal(s.status, "new");
  assert.equal(s.lag_seconds, 0);
  assert.deepEqual(readSiem(null).sinks, []);
});

test("lag is said in the unit a person thinks in", () => {
  assert.deepEqual(lagParts(2), { unit: "none", n: 0 });
  assert.deepEqual(lagParts(45), { unit: "s", n: 45 });
  assert.deepEqual(lagParts(600), { unit: "m", n: 10 });
  assert.deepEqual(lagParts(3 * 3600), { unit: "h", n: 3 });
  assert.deepEqual(lagParts(3 * 86400), { unit: "d", n: 3 });
});

test("tone: broken chain red, failing or late amber, paused quiet", () => {
  assert.equal(sinkTone({ status: "tampered", lag_seconds: 0 }), "bad");
  assert.equal(sinkTone({ status: "failing", lag_seconds: 0 }), "warn");
  assert.equal(sinkTone({ status: "ok", lag_seconds: 3600 }), "warn");
  assert.equal(sinkTone({ status: "ok", lag_seconds: 3 }), "ok");
  assert.equal(sinkTone({ status: "paused", lag_seconds: 0 }), "idle");
});

test("codes never reach the screen: they map to a sentence key, unknown ones to a generic one", () => {
  assert.equal(brokenKey("hash_mismatch"), "siem.broken.hash_mismatch");
  assert.equal(brokenKey("whatever"), "siem.broken.other");
  assert.equal(failKey("http_503"), "siem.fail.http_503");
  assert.equal(failKey("http_522"), "siem.fail.http_500");
  assert.equal(failKey("http_418"), "siem.fail.http_400");
  assert.equal(failKey("boom"), "siem.fail.other");
});

test("the form asks for https (or host:port for syslog) and a name", () => {
  const f = emptyForm();
  assert.deepEqual(formProblems(f), ["siem.form.needName", "siem.form.needHttps"]);
  assert.deepEqual(formProblems({ ...f, name: "Splunk", url: "https://siem.acme.com/hook" }), []);
  assert.deepEqual(formProblems({ ...f, kind: "syslog", name: "Arcsight", url: "https://x" }), ["siem.form.needHostPort"]);
  assert.deepEqual(formProblems({ ...f, kind: "syslog", name: "Arcsight", url: "siem.acme.com:6514" }), []);
});

test("the create body carries only the credentials that apply to the kind", () => {
  const f = { ...emptyForm(), name: " Splunk ", url: " https://siem.acme.com/hook ", token: "abc", signing_secret: "whsec_1", ca_pem: "PEM" };
  assert.deepEqual(createBody(f), { kind: "webhook", name: "Splunk", url: "https://siem.acme.com/hook", pii: "mask", from_start: false, headers: { Authorization: "Bearer abc" }, signing_secret: "whsec_1" });
  const y = createBody({ ...f, kind: "syslog", url: "siem.acme.com:6514" });
  assert.deepEqual(y, { kind: "syslog", name: "Splunk", url: "siem.acme.com:6514", pii: "mask", from_start: false, ca_pem: "PEM" });
});
