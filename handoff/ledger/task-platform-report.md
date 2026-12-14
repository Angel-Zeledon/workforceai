# WAVE13-PLATFORM: report (WIP, stopped at the coordinator's wrap-up)

Branch: `feat/studio-v2-platform` (worktree `.worktrees/sv2-platform`). The base is int20 `dc771df7`.
Commit: `82c8f11b`, a single WIP commit. The worktree is clean. Nothing was pushed. No VPS runs.
Design note: `design-platform.md` in this folder.

Checks run:
- `ast.parse` on all 35 changed .py files: OK.
- `json.load` on the en/es `errors.json` files: OK. These files were not modified.
- Staged diff scanned for control bytes: 0 found.

Not run, by the owner's rule: pytest, vitest, tsc, helm and terraform.

Extra local check: the own Exclusive C14N in `saml_xml.py` was compared with lxml on a SAML-shaped document. All 48 cases matched, covering every element × prefix lists × with/without comments. It also reproduces the W3C exc-c14n spec example.

## New dependencies

None. SAML, TOTP and WebAuthn are own code on the stdlib (`pyexpat`, `hmac`) plus `cryptography` and `PyJWT`, which were already dependencies.

python3-saml, pysaml2 and signxml were rejected because they need native xmlsec or lxml, which are not in the lock or the offline image. pyotp was not needed.

The Terraform providers (hashicorp/aws, kubernetes, helm, random, tls, cloudinit; all MPL-2.0) are operator tools that are not shipped or linked. Please confirm this classification.

## DONE (code written and committed, but untested)

- **Central permissions** (`pycaret_server/authz.py`):
  - Permission catalogue and role matrix: viewer, annotator, analyst, data_scientist, ml_engineer, admin, owner. Legacy roles (member, project_admin, service_account) are kept with no regression.
  - Route → permission classification (overrides, path rules, tag rules). A static check classified all 649 routes with 0 fallbacks.
  - Custom roles are custom permissions ∩ base role.
  - Session-strength / MFA policy (workspace `require_mfa`, `sso_satisfies_mfa`, installation `PYCARET_MFA_REQUIRED`).
- **Enforcement wiring:**
  - `auth/deps.py` calls `authz.prepare_request` on the bearer and API-key paths.
  - `_require_access` (api/workspaces.py) and `project_access._membership` call `authz.enforce_membership`.
  - The registry production promote re-checks `model.production`.
- **Roles:**
  - `analyst` and `annotator` added to `VALID_ROLES`, the members `Role` Literal and `SsoRole`. `annotator` is read-only at project level.
  - The members API accepts and returns `custom_role_id` / `custom_role_name`.
- **Data model:**
  - `db/platform_models.py`: 10 tables.
  - `WorkspaceMember.custom_role_id`, `Session.mfa` and `Session.auth_method`.
  - Migration `a7c3e9b1d5f2` (down: `f1a3c5e7b9d2`), reversible, using batch_alter for SQLite.
- **Routes for roles and policy** (`api/workspace_roles.py`, **not mounted yet**):
  - Permissions catalogue and my-permissions.
  - Custom-role CRUD, with a 409 when the role is in use and a limit of 50.
  - Group mappings via PUT replace (≤ 200).
  - Security policy; enabling it requires the caller's own MFA session.
- **Group → role sync** (`group_roles.py`):
  - The highest mapped role wins. An owner is never changed, and the last admin is never demoted.
  - Sync applies only when `group_role_sync` is on. Otherwise groups only set the initial role.
  - Shared JIT provisioning: `sso.resolve_federated_user` is used by OIDC (now reads the `groups` claim) and is ready for SAML.
- **2FA:**
  - Core (`mfa.py`): RFC 6238 TOTP with single-use steps via a conditional UPDATE, and 10 hashed recovery codes.
  - WebAuthn as a second factor: own CBOR/COSE, ES256/RS256/EdDSA, counter check, attestation "none".
  - Ceremonies use signed tokens, not memory, so they are multi-replica safe.
- **MFA routes** (`api/mfa.py`, **not mounted yet**):
  - `GET /auth/mfa`, TOTP setup/confirm, WebAuthn register options/verify, factor remove, recovery codes (password re-check).
  - `POST /auth/login/mfa` and `/auth/login/mfa/webauthn/options`, limited to 5 tries per mfa_token plus the per-user and per-IP limits.
- **Login wiring:**
  - Password login returns 401 `mfa_required` with `mfa_token` and `methods` when a factor exists.
  - Refresh keeps `mfa` / `auth_method`.
  - OIDC SSO sessions are tagged `sso`.
  - Google sign-in with a factor redirects to `/auth/google/callback#mfa_token=…&methods=…`. **The web app must handle this.**
  - Tokens carry the `mfa` / `am` claims.
- **SAML XML core** (`saml_xml.py`):
  - Hardened parser: no DTD, entities or PIs; depth and size limits.
  - Exclusive C14N.
  - Enveloped XML-DSig verification: one reference that must be the element itself; SHA-1 refused; key only from the configured certificates.
  - XML-Enc decryption (RSA-OAEP + AES-CBC/GCM).
  - Unique-ID check.
- **Config:** `mfa_required`, `webauthn_rp_id`, `webauthn_origins`, `saml_clock_skew_seconds`, `rate_limit_scim_per_minute`, `scheduler_enabled`.
- **Scheduler:** `PYCARET_SCHEDULER_ENABLED=false` starts APScheduler paused, so jobs are registered but never fire. A new `system:scheduled-jobs-reconcile` job runs every 60 s and resyncs `scheduled_jobs` changes made on other replicas. There is no leader lock (that belongs to PIPEDAG). Expect a merge touch in `app.py` and `scheduler.py`.
- **Helm** (sub-agent):
  - Migrate Job as a pre-upgrade hook.
  - API, worker, scheduler and GPU-worker Deployments.
  - HPA, PDB, NetworkPolicy, ServiceAccount, ExternalSecret / existingSecret, probes and resources.
  - values-dev / values-prod, a cert-manager example and NOTES.
  - `test_helm_chart.py`.
  - Chart 0.2.0.
  - GPU key: `gpuWorker`. **Reconcile with DLTRAIN's `gpuAgents`.**
  - Inferred and unverified: `PYCARET_STORAGE_REGION`, web `/healthz` on port 8080, uid 101.
- **Terraform** (sub-agent):
  - `modules/aws-eks` (EKS + RDS + ElastiCache + S3 + IRSA + Secrets Manager + Helm), `modules/single-vm` (cloud-init) and `single-vm/aws`.
  - Examples.
  - `test_terraform_modules.py`.
  - Air-gapped steps in `infra/install/README.md` and `self-hosting/install.mdx`.
  - New `self-hosting/terraform.mdx` (en/es).
  - Not run through `terraform validate`.
  - The Helm values keys in `helm.tf` must be reconciled with the final chart: `externalPostgres.existingSecret`, `existingSecretKey`.
- **Multi-replica audit** (sub-agent):
  - Fixed: Redis pubsub bridge (it was never wired), orchestrator `wait_for` with the Redis backend, an LRU cap on the serving cache (`serving_cache_max_models`), a TTL for the profile/doctor caches (`shared_cache_ttl_seconds`), and an entrypoint `PYCARET_REQUIRE_EXTERNAL_SECRETS`.
  - Tests: `test_multi_replica_pubsub.py` and `test_multi_replica_caches.py`.
  - Documented requirements: `runs_backend=redis`, S3 storage, a shared JWT and secrets key, and notebooks off in Kubernetes. The full table is in the agent output. The scheduler is out of scope (PIPEDAG).

## NOT DONE

1. **Mount the routers** in `app.py`: `mfa.router`, `workspace_roles.router` and `policy_router`. Register the OpenAPI tags `mfa`, `workspace-roles`, `workspace-security`, `saml` and `scim` in openapi.py.
2. **Error codes, en + es in `errors.json`, for every new code.** `test_error_codes.py` will fail until these exist. The codes are:
   - Roles and policy: `role_lacks_permission`, `workspace_requires_mfa`, `installation_requires_mfa`, `custom_role_*` (`not_found`, `base_invalid`, `permission_outside_base`, `name_invalid`, `name_taken`, `limit`, `in_use`), `unknown_permission`, `role_or_custom_role_required`, `group_mapping_*` (`duplicate`, `role_invalid`), `mfa_policy_needs_your_mfa`.
   - Login and factors: `mfa_required`, `mfa_code_invalid`, `mfa_token_invalid`, `mfa_token_expired`, `mfa_totp_exists`, `mfa_setup_not_started`, `mfa_not_enabled`, `mfa_factor_not_found`, `password_confirmation_required`.
   - WebAuthn: `webauthn_*` (`invalid`, `unsupported_key`, `not_available`, `limit`, `already_registered`).
3. **SAML protocol layer** (`saml.py` + `api/saml.py`):
   - AuthnRequest (redirect binding) and SP metadata.
   - IdP metadata import (XML or URL via `sso.check_idp_url`).
   - The ACS checks: Destination, Status, InResponseTo against the signed cookie, Issuer, Conditions/Audience, SubjectConfirmation Recipient/NotOnOrAfter, and the `SamlReplay` insert.
   - Attribute mapping into `sso.resolve_federated_user`.
   - IdP-initiated flow behind `allow_idp_initiated`.
   - Admin `/workspaces/{ws}/saml`.
   - Discover/start routing across OIDC and SAML, domain uniqueness across both tables, and `password_login_blocked` for SAML `enforce_sso`.
   - The plan is written down in `design-platform.md`.
4. **SCIM 2.0** (`/api/v1/scim/v2` Users/Groups with Okta and Entra PATCH, ServiceProviderConfig/Schemas/ResourceTypes) and admin `/workspaces/{ws}/scim-tokens`. Only the models and the migration exist.
5. **Tests** still to write:
   - `test_authz_routes.py`: walk `app.routes`, no fallback, per-role allow/deny.
   - `test_custom_roles.py`.
   - `test_mfa.py`: TOTP vectors from RFC 6238, replay, recovery codes, WebAuthn with a generated EC key, login flow.
   - `test_saml_xml.py`: c14n vectors, plus an lxml cross-check behind `importorskip`, sign/verify, wrapping, SHA-1 refusal, decryption.
   - `test_saml.py`, `test_scim.py` and a scheduler-flag/reconcile test.
   - Existing test to update: `test_security_datasources.py:398` must switch from data_scientist to ml_engineer, because data_scientist no longer has `connection.manage`.
   - Other existing tests may need role changes now that enforcement is live.
6. **SDK** methods (packages/sdk-python) and an **MCP** read tool (`my_permissions` / roles).
7. **Frontend** (en+es, vitest), not started:
   - Roles and custom roles, group mappings, security policy.
   - 2FA enrolment (QR from `otpauth_uri`), the login MFA step, and the Google `#mfa_token` hand-off.
   - SAML/SCIM admin.
8. **Docs** (en+es): roles-and-permissions, SAML/SCIM and 2FA pages.
9. Release notes / DECISIONS entries. Note that `docs/revamp/` is off-limits per the brief, so these belong in the ledger.

## Risks to review before merge

- **Enforcement is live** in the auth dependency and the membership funnel. Run the full API suite: any route whose classification is too strict will show up as a 403.
- `api/auth.py` login imports `api/mfa.py` lazily, so it works even while the router is unmounted.
- Google sign-in for accounts with a factor is now a two-step flow. The web app does not handle it yet, so those users cannot finish a Google sign-in until item 7 lands. Accounts without a factor are unaffected.
- The CRLF→LF normalisation warnings came from the sub-agents' files and are harmless.

## Session 2026-12-09 (Mac)

Branch `feat/studio-v2-platform` (worktree `.worktrees/sv2-platform`), 82c8f11bb..309cb1b34, 20 commits, not pushed. Only static checks ran: ast.parse with warnings as errors, json.load, no control bytes, no conflict markers, single Alembic head. **No pytest, vitest, tsc, eslint, helm or terraform has run.** Run them first at integration.

### Done
- **Central RBAC no longer narrows anyone.**
  - All 661 app routes were walked statically (now 688 with merged branches). Every route is classified, none falls through to the fallback.
  - `member`, `ml_engineer` and `data_scientist` all keep the old editor rights (`EDITOR = READ|BUILD|OPERATE`). Before this, data_scientist had lost "operate" and member had lost `approval.decide`.
  - Overrides keep viewers able to use what they could before: read-style POSTs (customers analyze/export, analyses run-once, data-source ask + delete turns, drivers analyze, data-prep preview, pipeline-spec previews, extract-job cancel/delete, synthetic, doctor dismissals, knowledge ask). They also give `model.predict` to trial predict and to the gateway's `/llm/v1/chat/completions` and `/embeddings`.
  - Demo accounts, superusers, API keys with scopes, agent tokens and public routes are unchanged.
  - Tests in `services/api/tests/test_authz_routes.py`: the route walk, legacy roles unchanged, per-role behaviour, custom roles, MFA policy, installation-wide MFA.
- **Migration** renamed `a7c3e9b1d5f2` → `3ee22fe321d9`, because wsowner, reasoncodes and scale already use that id. `down_revision` is still `f1a3c5e7b9d2`, and there is a single head.
- **Mounted**: the mfa router plus a new `admin_router` (`POST /admin/users/{id}/mfa/reset`, superuser only), workspace roles + security policy, SAML admin + public, SCIM admin + `/scim/v2` with its SCIM error handler. New OpenAPI tags with descriptions: saml, scim, mfa, workspace-roles, workspace-security.
- **SAML 2.0 SP**, own code (`saml.py`, `api/saml.py`, on top of the existing `saml_xml.py`):
  - Metadata, AuthnRequest over HTTP-Redirect, and a signed flow cookie.
  - The ACS checks Destination, Issuer, Status, InResponseTo or IdP-initiated (opt-in), a signature on the Response or the Assertion, EncryptedAssertion, Conditions + Audience, the bearer Recipient, NotOnOrAfter, SessionNotOnOrAfter, clock skew and a replay cache.
  - IdP metadata import from XML or a URL (egress-guarded).
  - One IdP per email domain across the installation (SAML vs SAML and SAML vs OIDC). Domains must be in the operator's allow-list.
  - SSO discover and start fall back to SAML.
  - `GET /workspaces/{ws}/saml/service-provider` returns the SP values before any save, which the web agent asked for.
- **SCIM 2.0** (`api/scim.py`):
  - Users and Groups CRUD, `filter eq`, paging, and PATCH in both the Okta and Entra dialects.
  - Workspace bearer tokens: at most 20, hashed, rate-limited, can't be created with an API key.
  - The email domain must be verified for the workspace. The owner is protected.
  - `active=false` removes the membership and revokes the user's sessions.
  - Group mappings set roles.
  - The first SAML/OIDC sign-in links a SCIM-provisioned account.
- **Errors**: 36 new codes en+es in `errors.json`. The scan finds no missing codes and no orphans.
- **SDK**: `mfa_status`, `my_permissions`, `permissions`, `roles`, `security_policy`. **MCP**: read tool `my_permissions`.
- **Docs en+es**: security/two-factor, roles-and-permissions, sso-saml, scim, plus nav links.
- **Web en+es**:
  - 2FA step at sign-in (password and Google).
  - Account → Security: TOTP with QR from our own encoder, security keys, recovery codes.
  - Settings → Roles & permissions, including the custom-role editor and custom roles in the members list.
  - Settings → SSO & provisioning: policy, SAML, SCIM tokens, group mappings.
  - A banner when the API answers 403 `*_requires_mfa`.
  - Admin "Reset two-step". HelpTips are ≤ 320 characters and there are no Spanish `_many` keys.
- **Tests written, not run**: `test_authz_routes.py`, `test_saml.py`, `test_saml_xml.py`, `test_mfa.py`, `test_scim.py`, the SDK/MCP tests, and vitest for QR, WebAuthn, MfaChallenge, TwoFactorPanel, WorkspaceRoles, WorkspaceIdentity, WorkspaceMembers custom roles and AdminUsers mfaReset.
- **New dependencies: none.** The QR code, C14N and XML-DSig/Enc are our own code. `cryptography` was already a dependency.

### New env vars
- `PYCARET_MFA_REQUIRED`: installation-wide 2FA.
- `PYCARET_WEBAUTHN_RP_ID` and `PYCARET_WEBAUTHN_ORIGINS`.
- `PYCARET_SAML_CLOCK_SKEW_SECONDS`: default 120, range 0..900.
- `PYCARET_RATE_LIMIT_SCIM_PER_MINUTE`: default 600.
- `PYCARET_SCHEDULER_ENABLED`.
- `PYCARET_SERVING_CACHE_MAX_MODELS` and `PYCARET_SHARED_CACHE_TTL_SECONDS`.
- `PYCARET_REQUIRE_EXTERNAL_SECRETS`: entrypoint check.

SAML/SSO also need the existing `PYCARET_PUBLIC_BASE_URL` and `PYCARET_SSO_ALLOWED_DOMAINS`. The SAML flow cookie is `SameSite=None; Secure`, so it needs https; over http it falls back to `lax`.

### Not done
- SAML Single Logout and signed AuthnRequests. The SP key and certificate are generated but not used to sign yet.
- Passkeys as a password replacement (they are a second factor only).
- Custom roles in the invite form.
- Terraform for GCP and Azure.
- Helm and Terraform have not been validated with their own tools.
- Terraform `helm.tf` value keys (`externalPostgres.existingSecret` / `existingSecretKey`) must be checked against `values.yaml`.

### Seams for integration
- **Helm**: this branch's `gpuWorker` and dltrain's `gpuAgents` must become one block.
- **Scheduler**: this branch's reconcile/resync and pipedag's scheduler leader lock both touch `app.py`/`scheduler.py`. Keep one leader mechanism.
- **Labeling**: `_require_access(allow_annotator=…)` and `auth/annotator_policy.py` will conflict with this branch's `_require_access`/`prepare_request`. Labeling's `service.access` skips `enforce_membership`, so custom roles and the MFA policy don't apply to those routes until they are routed through it. Classification rules are pre-added: labeling answer/adjudicate → `workspace.read`, the tag → `label.write`.
- **Validator / evidence**: rules are pre-added. Validation findings decision/recheck/respond → `workspace.read`, validation-settings → `settings.manage`, evidence packs and audit-chain verify → `audit.read`.
  - Validator is a capability (`validator_ids`), not a role.
  - `EVIDENCE_ROLES` lists a "validator" role that doesn't exist (dead entry).
- **OIDC vs SAML/SCIM**: OIDC still calls `require_team_feature`; SAML and SCIM have no plan gate, per the owner's no-plan-gating rule. Make them consistent at integration.

### Questions for the owner
1. **Terraform providers** (hashicorp/aws, helm, kubernetes, random) are MPL-2.0. They are operator tooling the user downloads at `terraform init`; we don't ship or link them. Is that OK, given the MIT/BSD/Apache/ISC/PSF rule for dependencies?
2. Viewers can still create synthetic copies and restore dismissed doctor findings (those handlers had no write guard before). Tighten these to `data.write`?
3. `data_scientist` stays equal to `member`. Narrower access is available through custom roles. OK?
4. The es concepts page (`concepts/roles-and-permissions.mdx`) has a stale `sourceHash` and needs a fresh translation pass.
