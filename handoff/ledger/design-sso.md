# design-sso: workspace SSO (OIDC), exportable audit log, workspace-bound keys

Branch feat/studio-v2-sso (worktree sv2-sso). Team plan. Source: market research "Lo minimo que falta" 1, 2, 5.

## 0. What the code already does (read first)

- Google login (`google_auth.py`, `api/google_auth.py`): authorization code + PKCE, state/nonce in a signed HttpOnly flow cookie, id_token verified against cached JWKS, ends on `/auth/google/callback#rt=<refresh>` which the web redeems via `/auth/refresh`. Global, env-configured, public. We reuse its PKCE helper, its fragment hand-off and the web `GoogleCallback` page; everything provider-specific (issuer, endpoints, JWKS) is per workspace and read from discovery.
- Audit (`audit.py`): ASGI middleware, one row per POST/PATCH/PUT/DELETE, action derived from the URL (`auth.api-keys` for both create and revoke; login is `login.create` with no user). Rows carry workspace_id only when the URL has one. Viewer: `GET /workspaces/{id}/audit-logs` (admin), limit<=500, filters action/user/target/since/until. No export, no retention, no semantic security events.
- API keys: ALREADY workspace-scoped. `ApiKey.workspace_id` + `auth/workspace_binding.py` (the request DB session only sees the bound workspace's memberships; superuser bypass dropped; account routes refused), tested in `test_workspace_bound_keys.py`. Gaps: a workspace admin cannot see or revoke members' keys; keys are not revoked when a member is removed; key create/revoke are not distinguishable in the audit log. Nothing about scoping needs a redesign, so item 5 is "verify + close the admin gaps", fully backward compatible (unbound keys keep working).
- Plan gating: only quota limits (`billing/plans.py`); no feature flags. Self-hosted (billing off) = everything allowed. We add `require_team_feature()`: billing off -> allowed; billing on -> workspace plan must be `team`, else 402 `plan_feature_required`.
- Roles: `owner|admin|project_admin|...`; ADMIN_ROLES pass `_require_admin`. Break-glass = role `owner`.
- Demo accounts are blocked through `demo.RESTRICTED_ROUTES`.

## 1. SSO

### Data model (migration `d9a3c5e7b1f4`, down `c5f1a8d3e7b9`)
`workspace_sso_configs`: id, created_at, updated_at, workspace_id (unique, FK cascade), enabled, issuer (str 512), client_id (256), client_secret_enc (Text, `crypto.encrypt`), allowed_domains (JSON list, lower-case), default_role (str 32), enforce_sso (bool). `user_identities.provider` widened 32 -> 64 (provider value `oidc:<workspace uuid>` = 41 chars, one identity namespace per workspace, so the same IdP `sub` in two workspaces never collides). Workspace audit retention lives in `Workspace.config["audit_retention_days"]` (no column).

### API (all under /api/v1, tag `sso`)
- `GET /workspaces/{id}/sso` admin: config (secret never returned: `client_secret_set`), plus `redirect_uri` to register at the IdP.
- `PUT /workspaces/{id}/sso` admin + Team: upsert. Validates: issuer https (http only where the egress operator opened it), egress guard, discovery fetch must answer with the same `issuer`, authorization/token/jwks URLs pass the same guard, domains well-formed and not claimed by another workspace's enabled config (409 `sso_domain_taken`), default_role not owner/admin-class (422 `sso_default_role_invalid`; allowed: viewer, member, data_scientist, ml_engineer). `enforce_sso` needs `enabled`, and the caller must be an `owner` (break-glass must exist: at least one owner member) else 422 `sso_enforce_needs_owner`. Secret optional on update (omitted = keep); required on first save.
- `DELETE /workspaces/{id}/sso` admin: removes config (and implicitly enforcement).
- `POST /workspaces/{id}/sso/test` admin: re-runs discovery and reports ok / code (no login).
- `POST /auth/sso/discover {email}` public, rate-limited by IP: `{sso: bool}`; true when the email domain belongs to an enabled config. No workspace name or id is returned.
- `GET /auth/sso/start?email=` -> 302 to the IdP (state, nonce, PKCE S256, login_hint, scope `openid email profile`). Flow cookie `mlflow_sso_oauth` (path `/api/v1/auth/sso`) signed with the JWT secret, 10 minutes, carries workspace id, state, nonce, verifier. Redirect URI always `<public_base_url>/api/v1/auth/sso/callback`.
- `GET /auth/sso/callback` -> verifies cookie/state, exchanges the code (client_secret_post, or basic when the IdP only advertises basic), verifies the id_token (RS256 only, JWKS from discovery cached 1h per jwks_uri with one forced refresh on unknown kid, `iss` == configured issuer, `aud` contains client_id (and `azp` equal when several), `exp`, `iat`, `nonce`), requires `email` and `email_verified` true (Entra: also accepts `xms_edov` true, since Entra emits no email_verified), email domain in allowed list. Then:
  1. identity `(oidc:<ws>, sub)` exists -> that user; must still be active, not demo, and still a member (removed member -> `sso_member_removed`, never re-added silently).
  2. no identity, no user with that email -> JIT create user (no password, email verified, no personal workspace) + membership in THIS workspace with `default_role` + identity. Nothing else is created.
  3. no identity, user with that email exists -> refused `sso_account_exists`. Reason: we have no DNS proof that the workspace admin owns the domain; linking would let any Team admin who points the workspace at an IdP they control take over an existing account. (Open question: DNS TXT domain verification would allow safe linking; not in this task.)
  Session creation, last_login_at, fragment hand-off identical to Google. Errors go to `/login?sso_error=<code>`.

### Enforce SSO
A user with a membership in a workspace whose config has `enforce_sso` and `enabled` may not use the password login unless their role there is `owner` (break-glass). Applied in `POST /auth/login` (403 `sso_required`, only after the password verified, so it is not an account oracle), in the Google callback (`sso_required`), and password reset leaves tokens unusable anyway. Refresh tokens already issued, and API keys, keep working (programmatic; revoke from the keys card). Documented in the UI hint.

### Security notes
SSRF: every IdP URL passes `check_llm_base_url`-style https policy and every request goes through `guarded_http_client()` (connect-time IP pin, no redirects, no env proxies); 10 s timeouts; discovery and JWKS responses capped at 256 KB; JWKS cache bounded. Secret is encrypted at rest with `crypto.encrypt` and scrubbed from audit payloads (field name `client_secret` matches the redaction rules; the SSO config route is also registered as secret route). Login CSRF: browser-bound cookie. Open redirect: none (no `next` parameter).

## 2. Audit export + retention (Team)

- Semantic security events written by `audit.record_event(...)` (method `EVENT`, one row each, in addition to the middleware row): `auth.login.success`, `auth.login.failure`, `auth.sso.login.success`, `auth.sso.login.failure`, `sso.config.update`, `sso.config.delete`, `member.role.change`, `member.add`, `member.remove`, `api_key.create`, `api_key.revoke`, `audit.export`, `audit.retention.update`, `audit.purge`. Login events have no workspace in the URL: workspace_id is set for SSO events; password-login events are visible to a workspace admin through "member of this workspace" (rows with action prefix `auth.` and user_id in members).
- `GET /workspaces/{id}/audit-logs/export?format=csv|jsonl&since&until&user_id&action&limit` admin + Team: streamed in keyset batches of 500 (`created_at desc, id`), hard cap `PYCARET_AUDIT_EXPORT_MAX_ROWS` (default 100000, request `limit` may lower it), headers `X-Export-Rows`, `X-Export-Truncated`, `Content-Disposition`. CSV cells that start with `= + - @` are prefixed with `'` (formula injection). Rate-limited per user. An `audit.export` event records filters and row count.
- `GET/PUT /workspaces/{id}/audit-retention` admin + Team: `days` null (keep) or 30..3650. `scheduler.run_audit_retention` (daily) deletes workspace rows older than the window and writes one `audit.purge` event with the count.
- The existing JSON list endpoint stays available to every plan (it is the same data, paged).

## 3. API keys per workspace
- `GET /workspaces/{id}/api-keys` admin: every key bound to the workspace (owner email, scopes, last used).
- `DELETE /workspaces/{id}/api-keys/{key_id}` admin: revoke any key bound to this workspace.
- Removing a member revokes that member's keys bound to the workspace.
- Create/revoke emit `api_key.*` events. Not changed: unbound keys keep working.

## 4. Web (en + es)
- Login: after the email is typed (blur) the page calls discover; if SSO, the password field is replaced by a "Continue with your organization's sign-in" button and a short explanation; `?sso_error=` shows a coded message.
- Settings hub: new section `security` (admin sections: SSO card, audit export + retention card, workspace keys card), HelpTips on issuer, client id/secret, allowed domains, default role, enforce SSO, break-glass, retention, workspace-bound key. Non-Team plan: card shows an upgrade note (the API answers 402 `plan_feature_required`).

## 5. Limits and open questions
- One IdP per workspace; one workspace per domain. No SCIM, no group->role mapping, no SAML.
- Domain ownership is not proven (see 1.3); claiming a domain can block its real owner (support removes it).
- Enforcement does not kill live sessions.
