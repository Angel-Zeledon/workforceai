# task-evidence report (wave 10, branch feat/studio-v2-evidence, commit 5a86b02a on int20 1a8672bb)

Status: submitted evidence-py1 and evidence-ci1, awaiting controller. NOTHING has been run yet (no local runs by rule), so
no test totals exist. Design: design-evidence.md (includes an "As built" section).

## Built
- Evidence pack: ZIP per deployment (optional served version in the same family) and period (default 90 days), background job
  (jobs kind evidence_pack, in-process pool or redis worker handler), stored under artifact_dir/evidence, table evidence_packs.
- Pluggable providers (`pycaret_server/evidence/providers.py`, `@evidence_provider`, list `PROVIDER_MODULES` in
  `evidence/__init__.py`). Built in: identity (artifact SHA-256, hyperparameters, features, training data source/version/rows/content
  hash, engine+server versions), model_card (JSON + PDF), fairness, holdout (validation + holdout evaluations), approvals,
  decision_rules (+ overrides found in audit), deployments (versions, challengers, retrain decisions, events), drift, monitoring,
  audit (entries + chain check). Empty parts are listed in providers.json with a reason; a failing provider never stops the pack;
  bad/duplicate paths and oversize files are skipped and reported.
- Integrity: manifest.json (SHA-256 + size per file), manifest.sig.json (Ed25519 via `cryptography`, already a dependency).
  Key derived with HKDF from PYCARET_EVIDENCE_SIGNING_KEY, else secrets key, else JWT secret. Verify: POST /evidence/verify,
  page /evidence/verify, CLI `python -m pycaret_server.evidence.verify pack.zip --key-id ...`. Statuses intact / altered (which
  files modified/missing/extra) / unverified_key / invalid.
- Audit hash chain: audit_logs gets chain_scope, chain_actor, chain_seq, prev_hash, entry_hash (before_flush hook, covers the
  middleware, record_event and the 5 direct writers). Verify endpoint GET /workspaces/{id}/audit-chain/verify. Migration
  e7c3a9b1d5f2 (after f1a3c5e7b9d2, single head), no backfill. The pack's signed manifest stores the chain head.
- REST tag evidence (registered in openapi.py), access owner/admin/project_admin/validator + superuser; generate, download and
  verify audited (evidence.generate / generated / download / verify); rate limits; one active pack per deployment; demo refused.
- MCP read tool list_evidence_packs. UI: Evidence tab on the deployment page, /evidence/verify page, HelpTips, en+es. Docs en+es:
  new nav section "Model validation" (evidence-pack, audit-log-integrity), MCP table rows. Release-notes entry.
- Tests written: services/api/tests/test_evidence.py, test_audit_chain.py; MCP test in packages/mcp-server/tests/test_tools.py;
  vitest EvidencePanel.test.tsx, EvidenceVerify.test.tsx. 10 new error codes en+es.

## Submitted (nothing finished until the controller reports)
- evidence-py1: test_evidence, test_audit_chain, test_error_codes, test_public_api, mcp test_tools, plus test_audit_export,
  test_compliance, test_model_approvals (they touch audit rows / the compliance card).
- evidence-ci1: vpsci ALL (tsc + eslint + vitest).

## Decisions the owner should know
- No `validator` role exists on this base: the name is accepted by the access check (EVIDENCE_ROLES) so the validator branch needs no
  change here; today only owner/admin/project_admin/superuser get access.
- Tamper evidence has limits (documented in the docs and in manifest): chain starts at upgrade; deleting the newest rows is not
  visible from the chain alone (compare the head stored in an older pack); anyone controlling the server can sign. The chain hash is
  to the second and uses chain_actor, so deleted users/workspaces and MySQL do not cause false alarms.
- Audit retention (audit_export.apply_retention) deletes oldest rows per workspace: verification starts at the first remaining row.
- Signing key rotates with the secret it derives from: set PYCARET_EVIDENCE_SIGNING_KEY in production (documented). Old packs then
  verify as unverified_key against the new key id.
- Integration: re-chain the migration; add sibling providers by appending their module to PROVIDER_MODULES; the docs nav section
  "model-validation" in apps/site/lib/docs/nav.ts will conflict with siblings that also create it (merge items into one section).
- SQLite writers now use BEGIN IMMEDIATE when the audit hook runs outside an open transaction (dev/test only); Postgres uses an advisory
  lock per chain.

## Not verified / not done
- Everything above is unexecuted code (ast.parse and a control-character scan only). Likely failure spots if a run fails: the
  SQLite lock in db/audit_chain.py, card_mod.build inside the model_card provider under test data, route-scope/OpenAPI coverage
  tests for the new routes, and typed i18n keys in the two new React files.
- Not done: user-menu entry for the verify page, deleting packs, scheduled packs, RFC 3161 timestamping, a PDF summary.
