// Unit tests of the MCP company-login helpers (run: npm run test:unit).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  defaultScopes, isOAuthMcp, loginAction, loginReturn, loginState, oauthDraftError, oauthErrorKey, offeredScopes, reasonKey, toggleScope,
} from "./mcpOauth.ts";
import { draftToMcpSource, emptyMcpDraft, oauthSource, validateMcp } from "./mcpSource.ts";

const probe = (over = {}) => ({ required: true, issuer_host: "login.example.com", scopes_supported: ["a", "b", "offline_access"], recommended_scopes: ["a", "offline_access"], can_register: true, ...over });

test("the scopes ticked first are the ones the server asks for, never everything", () => {
  assert.deepEqual(defaultScopes(probe()), ["a", "offline_access"]);
  assert.deepEqual(offeredScopes(probe()), ["a", "offline_access", "b"]);
  assert.deepEqual(toggleScope(["a"], "b"), ["a", "b"]);
  assert.deepEqual(toggleScope(["a", "b"], "a"), ["b"]);
});

test("without dynamic registration the admin must give a client id; without any scope there is nothing to approve", () => {
  assert.equal(oauthDraftError(probe({ can_register: false }), ["a"], " "), "client_required");
  assert.equal(oauthDraftError(probe({ can_register: false }), ["a"], "app-1"), undefined);
  assert.equal(oauthDraftError(probe(), [], ""), "no_scopes");
  assert.equal(oauthDraftError(probe({ recommended_scopes: [] }), [], ""), undefined);
});

test("the source of a login server carries no key and no tools", () => {
  const s = oauthSource(" https://mcp.example.com/mcp ", ["a"], " ERP ");
  assert.deepEqual(s, { base_url: "https://mcp.example.com/mcp", auth: { style: "oauth" }, oauth: { scopes: ["a"] }, description: "ERP" });
  assert.equal("tools" in s, false);
  const d = { ...emptyMcpDraft(), base_url: "https://mcp.example.com/mcp", login: "oauth", oauth_scopes: ["a"], auth_style: "header" };
  assert.deepEqual(draftToMcpSource(d).auth, { style: "oauth" });
  assert.deepEqual(validateMcp(d), {}, "a login server needs neither a header name nor discovered tools to be created");
  assert.equal(draftToMcpSource(emptyMcpDraft()).auth.style, "bearer");
});

test("the state of the login says what the admin has to do", () => {
  const c = (status, style = "oauth") => ({ provider: "mcp", status, credential: null, source: { base_url: "https://x", auth: { style } } });
  assert.equal(loginState(c("pending")), "not_started");
  assert.equal(loginState(c("active")), "connected");
  assert.equal(loginState(c("needs_reauth")), "reauth");
  assert.equal(loginState(c("error")), "failed");
  assert.equal(loginState(c("active", "bearer")), "off");
  assert.equal(isOAuthMcp({ provider: "slack", source: { auth: { style: "oauth" } } }), false);
  assert.equal(loginAction("not_started"), "connect");
  assert.equal(loginAction("reauth"), "reconnect");
  assert.equal(loginAction("off"), null);
});

test("reasons and errors map to screen text, unknown ones to a generic line", () => {
  assert.equal(reasonKey("oauth_invalid_grant"), "mcpoauth.reason.oauth_invalid_grant");
  assert.equal(reasonKey("something_new"), "mcpoauth.reason.other");
  assert.equal(reasonKey(undefined), "mcpoauth.reason.other");
  assert.equal(oauthErrorKey("oauth_client_required"), "clientRequired");
  assert.equal(oauthErrorKey("address_not_allowed"), "blocked");
  assert.equal(oauthErrorKey("whatever"), "failed");
});

test("the return from the authorization server is read from the address", () => {
  assert.deepEqual(loginReturn("?connection=cn_1&connected=1"), { id: "cn_1", ok: true, reason: "" });
  assert.deepEqual(loginReturn("?connection=cn_1&error=consent_denied"), { id: "cn_1", ok: false, reason: "consent_denied" });
  assert.equal(loginReturn("?tab=access"), null);
  assert.equal(loginReturn("?connection=cn_1"), null);
});
