# WAVE13-PLATFORM — enterprise platform parity (design note)

Branch `feat/studio-v2-platform` (worktree `.worktrees/sv2-platform`, base int20 `dc771df7`). Migration chains after
`f1a3c5e7b9d2` (one head on the branch).

## What exists (checked in code)
- Auth: JWT access (`tv` claim) + rotating refresh sessions (`auth/deps.py`, `auth/tokens.py`, `api/auth.py`),
  API keys with scopes derived from the matched route (`auth/scopes.py`, `ROUTE_SCOPE_OVERRIDES`), workspace-bound
  keys enforced on the DB session (`auth/workspace_binding.py`, `db.info` + ORM criteria). Good precedent: *policy
  derived from the matched route, overrides table, test walks the routes*. We reuse that shape.
- OIDC SSO per workspace (`sso.py`, `api/sso.py`, `WorkspaceSsoConfig`): domain routing through operator-verified
  domains (`PYCARET_SSO_ALLOWED_DOMAINS`), JIT into one workspace, never links an existing account by email, enforce
  SSO with owner break-glass. Google sign-in (`google_auth.py`). No SAML, no SCIM, no groups.
- Roles: 8 strings in `VALID_ROLES`; real checks are 3 tiers spread over ~140 call sites: `_require_access` (member),
  `require_workspace_writer` / `READ_ONLY_WORKSPACE_ROLES` (writer), `_require_admin` / `ADMIN_ROLES`,
  `_require_owner_or_admin`, plus project roles (`project_access.py`). data_scientist = ml_engineer = member.
- No 2FA. Audit log + export exist (`audit.py`). Helm chart partial (no migration job, no HPA/NetworkPolicy/probes
  review), Terraform = READMEs only, air-gapped bundle + `mlflowctl` exist.
- Scheduler: APScheduler per API process, `threading.Lock` only. PIPEDAG (wave12) adds the leader lock
  (`scheduler_leases`, `leader_gate`) — **not done here**.

## 1. SAML 2.0 SSO (own code, no new dependency)
Library check: python3-saml (MIT) and pysaml2 (Apache-2.0) both need the native `xmlsec1`/`libxmlsec1`; signxml
(Apache-2.0) pulls lxml. None is in the lock or in the offline test image. Decision: **own SP implementation on the
standard library + `cryptography` (already a dep)**: a hardened pyexpat parser (no DTD, no entities, no external refs,
size cap), our own Exclusive XML Canonicalization 1.0 (the only c14n accepted), XML-DSig verify (RSA-SHA256/512,
ECDSA-SHA256/384; SHA-1 refused), optional EncryptedAssertion decryption (RSA-OAEP key transport; AES-CBC/GCM).
Anti-wrapping rule: locate the one `Assertion` structurally (direct child of `Response`), then verify *that node*
(its own enveloped signature, or the Response's signature whose Reference is the Response root); IDs must be unique
in the document; the data we read is the node we verified. Comments are dropped consistently by parser and c14n.
- Table `workspace_saml_configs` (one per workspace): idp_entity_id, idp_sso_url, idp_certs (PEM list, rotation =
  several), sp key pair (generated, private key encrypted with `crypto`), allowed_domains, default_role, enabled,
  enforce_sso, allow_idp_initiated, attribute mapping (email/name/groups attribute names), groups_sync.
- Routes: admin `GET/PUT/DELETE /workspaces/{ws}/saml`, `POST /workspaces/{ws}/saml/metadata` (import IdP metadata
  XML or URL through the egress guard); public `GET /auth/saml/{ws}/metadata` (SP metadata XML),
  `GET /auth/saml/{ws}/login` (SP-initiated, HTTP-Redirect AuthnRequest, request id + browser binding in a signed
  cookie, SameSite=None on https), `POST /auth/saml/{ws}/acs` (HTTP-POST). IdP-initiated only when allowed.
  `/auth/sso/discover|start` route by domain to OIDC *or* SAML (a domain is claimed by one config installation-wide).
- Checks: Destination, Issuer, Status Success, InResponseTo (SP-initiated) / absent (IdP-initiated), Conditions
  NotBefore/NotOnOrAfter (+-3 min skew), AudienceRestriction = SP entity id, SubjectConfirmation Bearer (Recipient =
  ACS, NotOnOrAfter), AuthnStatement SessionNotOnOrAfter; replay: assertion id stored in `saml_replay_cache` (unique
  PK, DB-backed so it holds across replicas). JIT exactly like OIDC (`resolve_user` rules shared). Login hands off
  like OIDC (`/auth/google/callback#rt=`).

## SCIM 2.0 (Okta / Entra)
`/api/v1/scim/v2/{ServiceProviderConfig,ResourceTypes,Schemas,Users,Groups}`; bearer token per workspace
(`workspace_scim_tokens`, SHA-256 hash, shown once, revocable, session-only creation, admin only). Users: list with
`filter` (`userName eq`, `externalId eq`, `emails.value eq`, `active eq`), `startIndex`/`count`, create, get, PUT,
PATCH (Okta + Entra dialects: case-insensitive ops, string booleans, path-less replace), DELETE. Groups: list
(`displayName eq`, `excludedAttributes=members`), create, get, PUT, PATCH (add/remove/replace members, Entra
`members[value eq "id"]`), DELETE. Tables `scim_groups`, `scim_group_members`; SCIM users get a
`UserIdentity(provider="scim:{ws}", subject=externalId or id)`. SCIM only manages users it provisioned or members of
its workspace; `active=false` removes the membership (and deactivates the account only when SCIM created it and it
has no other workspace), revokes sessions. Errors use the SCIM error schema (not `ApiError`).

## Group -> role mapping
Table `workspace_group_mappings(workspace_id, group, role | custom_role_id)`. Groups come from SAML (groups
attribute), OIDC (`groups` claim when present) and SCIM groups. When `groups_sync` is on: at each SSO sign-in / SCIM
membership change the member's role = highest mapped role (never `owner`, never demotes an owner, never removes the
last admin); no mapped group = config default role. Audited (`member.role.sync`).

## 2. Two-factor authentication (own RFC 6238 code, no pyotp needed)
- `user_mfa_factors` (totp: secret encrypted, last used step for replay; webauthn: credential id, COSE public key,
  sign count, name) + `user_recovery_codes` (10 codes, SHA-256, single use).
- Account routes (session only): `GET /auth/mfa`, `POST /auth/mfa/totp/setup` (password re-check when the account
  has one) -> secret + otpauth URI, `POST /auth/mfa/totp/confirm` -> recovery codes once, `DELETE /auth/mfa/totp`,
  `POST /auth/mfa/recovery-codes` (regenerate), WebAuthn `POST /auth/mfa/webauthn/register/options|verify`,
  `DELETE /auth/mfa/webauthn/{id}`.
- Login: password OK + factor enrolled -> 401 `mfa_required` with `mfa_token` (5 min signed JWT bound to `tv`) and
  `methods`; `POST /auth/login/mfa {mfa_token, code | recovery_code | webauthn}` -> tokens; WebAuthn assertion options
  at `POST /auth/login/mfa/webauthn/options`. Rate-limited per token and IP; TOTP step replay refused (DB column, so
  it holds across replicas).
- WebAuthn: own verifier (minimal CBOR, COSE EC2 P-256 / RSA / Ed25519, rpIdHash, UP flag, challenge, origin, sign
  counter), attestation `none` (we do not verify attestation statements; documented). A passkey here is a second
  factor, not a password replacement.
- Session strength: access token claim `mfa` (true after a second factor, or an SSO sign-in when the workspace trusts
  the IdP's MFA), copied onto the refresh session row (`sessions.mfa`) so refresh keeps it.
- Policy: `workspace_security_policies(require_mfa, sso_satisfies_mfa)`; with `require_mfa` a member whose session is
  not `mfa` gets 403 `workspace_requires_mfa` (param `enrolled`) on every workspace-scoped route (central check, see
  3); API keys of users without a factor are refused there too. Enabling needs an MFA session (no self lock-out).
  Installation-wide `PYCARET_MFA_REQUIRED` for every user.

## 3. Permission matrix, central enforcement, custom roles
`pycaret_server/authz.py`. Permissions (tier):
read: `workspace.read`, `model.predict`, `comment.write` | write: `data.write`, `experiment.write`, `analysis.write`,
`model.register`, `label.write`, `llm.use`, `report.share` | operate: `deployment.manage`, `model.production`,
`schedule.manage`, `monitoring.manage`, `compute.manage`, `connection.manage`, `llm.manage`, `approval.decide` |
admin: `member.manage`, `settings.manage`, `audit.read`, `apikey.manage` | owner: `billing.manage`, `workspace.delete`.

| role | permissions |
|---|---|
| owner | all |
| admin | all but `workspace.delete` (today's handlers already keep deletion for owners where they do) |
| project_admin (legacy) | all but billing/delete (handlers keep the rest admin-only as today) |
| member (legacy "full editor") | read + write + operate (unchanged behaviour) |
| ml_engineer | read + write + operate |
| data_scientist | read + write (no deployments to production, no connections/secrets, no schedules/compute) |
| analyst | read + `analysis.write`, `llm.use`, `report.share` |
| annotator | `workspace.read`, `comment.write`, `label.write` (role itself comes from the LABELING branch) |
| viewer | read tier |
| service_account | `workspace.read`, `model.predict` |

Route permission = derived from the matched route like API-key scopes: exempt prefixes (auth, setup, admin,
public pages, SCIM, agent protocol, billing webhooks), then `(method, path)` overrides, then tag rules (tag -> read
perm / write perm). Unknown tag at runtime falls back (GET -> `workspace.read`, else `experiment.write`) so a new
route never 500s, but the route-walk test fails until it is classified.
Enforcement, once, centrally: the auth dependency (`get_current_user*`, which every protected route has) stores the
route permission + session strength in `db.info` (same request-scoped session trick as workspace-bound keys) and, when
the path has `workspace_id`, checks it immediately. Object routes (`/deployments/{id}` ...) are covered by the funnel
every workspace check already passes through: `_require_access` and `project_access._membership` call
`authz.enforce_membership`. Handlers keep their coarse checks (ceiling); the matrix is the fine gate. Body-dependent
cases use `authz.require(db, user, ws, perm)` in the handler (registry status -> `production`).
Custom roles: `workspace_roles(name, description, base_role, permissions)`; member gets `custom_role_id`; effective
permissions = custom ∩ base role (a custom role only narrows; base role keeps the handler checks coherent). A role in
use cannot be deleted. Routes: `GET /workspaces/{ws}/permissions` (catalogue + matrix), `GET /workspaces/{ws}/
my-permissions`, CRUD `/workspaces/{ws}/roles`, members API accepts `custom_role_id`, `GET/PUT /workspaces/{ws}/
group-mappings`, `GET/PUT /workspaces/{ws}/security-policy`. Tests walk `app.routes`: every route classified; spot
checks; per-role allow/deny on representative routes.
Behaviour change (intended): data_scientist / ml_engineer / new analyst now differ from member; docs updated.

## 4. Helm completeness (`infra/helm/pycaret`)
Migration Job (`pre-install,pre-upgrade` hook, `pycaret-server migrate`), api / worker / **scheduler** Deployments
(scheduler = one replica running the in-process scheduler; API replicas run with `PYCARET_SCHEDULER_ENABLED=false`;
compatible with PIPEDAG's lock, which then only guards misconfiguration), HPA (api, worker), PDBs, resources,
readiness/liveness/startup probes, `gpuWorker` pool option (nodeSelector/tolerations/`nvidia.com/gpu`; DLTRAIN's
`gpuAgents` key left free), ingress + cert-manager example, external Postgres/Redis/S3 values, secrets via existing
Secret (`existingSecret`) or ExternalSecret, NetworkPolicies, ServiceAccount. Tests: Python structural render checks
(values references exist, hooks, probes, selectors match labels) — no helm binary in the test image.

## 5. Terraform (`infra/terraform`, own HCL)
`modules/aws-eks` (VPC, EKS + node groups incl. optional GPU group, RDS Postgres, ElastiCache Redis, S3 + IRSA, Secrets
Manager, Helm release of the chart), `modules/single-vm` (cloud-init for Docker + the installer, usable on any cloud;
AWS EC2 example), `examples/`. Works with Terraform or OpenTofu. Air-gapped doc updated (bundle + Helm images
mirror). Static tests (files, variables documented, no hard-coded secrets).

## 6. Multi-replica audit
Find in-process state (caches, locks, in-memory queues/rate limits, file state, scheduler registration) that breaks
with >1 API replica; fix (DB/Redis-backed, idempotent) or document. Scheduler registration sync across replicas
(periodic reconcile from `scheduled_jobs`) is in scope; the leader lock is PIPEDAG's.

## Limits / rate limits
SCIM: 600 req/min per token, page size <= 200, 10 000 members per workspace via SCIM. SAML: response <= 256 KB,
metadata <= 512 KB. MFA verify: 5 tries per mfa_token, IP limit like login. Custom roles <= 50 per workspace, group
mappings <= 200. No evaluation-cap needed (no compute spent).

## Not done / open
- Passkeys as *password replacement* (only as a second factor). Attestation verification (MDS) not done.
- SAML Single Logout, signed AuthnRequests (IdPs we target do not require them; metadata says `AuthnRequestsSigned=false`).
- GCP/Azure Terraform modules (READMEs keep pointing to the Helm chart).
