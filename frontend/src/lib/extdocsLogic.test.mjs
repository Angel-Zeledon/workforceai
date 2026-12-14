import test from "node:test";
import assert from "node:assert/strict";
import { sourceState, splitList, formProblem, connectBody, errorId, safeLink, labelRows, formOf, emptyForm, shortId } from "./extdocsLogic.ts";

const src = (o = {}) => ({ provider: "m365", connected: true, config: {}, syncing: false, indexed: 0, excluded_by_label: 0, labels: [], ...o });

test("the card says what is happening with a source", () => {
  assert.equal(sourceState(src({ connected: false })), "off");
  assert.equal(sourceState(src({ last_error: "auth_failed", last_sync: "2026-12-08T10:00:00Z" })), "problem");
  assert.equal(sourceState(src({ syncing: true })), "syncing");
  assert.equal(sourceState(src()), "waiting");
  assert.equal(sourceState(src({ last_sync: "2026-12-08T10:00:00Z" })), "ok");
});

test("lists are split by line, comma or semicolon without repeats", () => {
  assert.deepEqual(splitList("a\n b ,c;a\n\n"), ["a", "b", "c"]);
  assert.deepEqual(splitList("   "), []);
});

test("Microsoft 365 needs the directory, the application and a secret (kept when already saved)", () => {
  const f = { ...emptyForm(), tenant_id: "t", client_id: "c" };
  assert.equal(formProblem("m365", f, false), "secret");
  assert.equal(formProblem("m365", f, true), "");
  assert.equal(formProblem("m365", { ...f, tenant_id: " " }, true), "tenant");
  assert.equal(formProblem("m365", { ...f, client_id: "" }, true), "client");
});

test("Google needs an administrator address and a service account key that reads as one", () => {
  const f = { ...emptyForm(), sync_user: "admin@empresa.com" };
  assert.equal(formProblem("google", f, false), "key");
  assert.equal(formProblem("google", f, true), "");
  assert.equal(formProblem("google", { ...f, service_account_json: "not json" }, true), "key");
  assert.equal(formProblem("google", { ...f, service_account_json: '{"client_email":"a@b"}' }, true), "key");
  assert.equal(formProblem("google", { ...f, service_account_json: '{"client_email":"a@b","private_key":"x"}' }, false), "");
  assert.equal(formProblem("google", { ...f, sync_user: "admin" }, true), "user");
});

test("an empty secret is not sent, so the server keeps the saved one", () => {
  const f = { ...emptyForm(), tenant_id: " t ", client_id: "c", sites: "s1\ns2" };
  assert.deepEqual(connectBody("m365", f), { tenant_id: "t", client_id: "c", site_ids: ["s1", "s2"], drive_ids: [], auth_mode: "prefer" });
  assert.equal(connectBody("m365", { ...f, client_secret: " x " }).client_secret, "x");
  const g = { ...emptyForm(), sync_user: "a@b.co", domain: "b.co", label_ids: "L1, L2" };
  assert.deepEqual(connectBody("google", g), { sync_user: "a@b.co", domain: "b.co", label_ids: ["L1", "L2"], auth_mode: "prefer", oauth_client_id: "" });
  assert.equal(connectBody("google", { ...g, service_account_json: "{}" }).service_account_json, "{}");
});

test("the form of a saved connection shows its settings and never a secret", () => {
  const f = formOf(src({ config: { tenant_id: "t", client_id: "c", site_ids: ["a", "b"] } }));
  assert.equal(f.tenant_id, "t");
  assert.equal(f.sites, "a\nb");
  assert.equal(f.client_secret, "");
  assert.equal(f.service_account_json, "");
});

test("codes become the sentence of a person, never the code", () => {
  assert.equal(errorId("extdocs_auth_failed"), "auth_failed");
  assert.equal(errorId("auth_failed"), "auth_failed");
  assert.equal(errorId("extdocs_invalid"), "invalid");
  assert.equal(errorId("extdocs_unavailable", 502), "unavailable");
  assert.equal(errorId(undefined, 403), "forbidden");
  assert.equal(errorId("forbidden"), "forbidden");
  assert.equal(errorId("not_found"), "notfound");
  assert.equal(errorId("whatever", 500), "failed");
});

test("only https addresses without credentials are opened", () => {
  assert.equal(safeLink("https://contoso.sharepoint.com/a"), "https://contoso.sharepoint.com/a");
  assert.equal(safeLink("http://contoso.sharepoint.com/a"), "");
  assert.equal(safeLink("javascript:alert(1)"), "");
  assert.equal(safeLink("https://user:pw@x.com/"), "");
  assert.equal(safeLink("nonsense"), "");
});

test("labels waiting for a decision come first", () => {
  const rows = labelRows([{ id: "b", count: 1, allowed: true }, { id: "a", count: 2, allowed: false }, { id: "c", count: 9, allowed: false }]);
  assert.deepEqual(rows.map((r) => r.id), ["c", "a", "b"]);
  assert.equal(shortId("abc"), "abc");
  assert.ok(shortId("x".repeat(60)).length < 30);
});
