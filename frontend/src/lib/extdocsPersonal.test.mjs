import test from "node:test";
import assert from "node:assert/strict";
import { formProblem, connectBody, errorId, emptyForm, consentResult } from "./extdocsLogic.ts";

test("personal accounts: the mode travels with the form, the OAuth client is required only when every person must connect", () => {
  const f = { ...emptyForm(), sync_user: "a@x.com", service_account_json: '{"client_email":"a","private_key":"b"}' };
  assert.equal(f.auth_mode, "prefer");
  assert.equal(connectBody("google", f).auth_mode, "prefer");
  assert.equal(formProblem("google", { ...f, auth_mode: "required" }, true), "oauth");
  assert.equal(formProblem("google", { ...f, auth_mode: "required", oauth_client_id: "c", oauth_client_secret: "s" }, true), "");
  assert.equal(connectBody("google", { ...f, oauth_client_id: "c", oauth_client_secret: " s " }).oauth_client_secret, "s");
  assert.equal("oauth_client_secret" in connectBody("google", f), false);
  assert.equal(errorId("extdocs_account"), "account");
  assert.equal(errorId("extdocs_personal_off"), "personal_off");
  assert.equal(consentResult("conectada"), "conectada");
  assert.equal(consentResult("<script>"), "");
  assert.equal(consentResult(null), "");
});
