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
