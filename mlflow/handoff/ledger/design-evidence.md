# Design: Evidence pack (wave 10, branch feat/studio-v2-evidence)

## Problem
A bank / fintech / cooperative has to hand model-risk and external auditors one package that
proves, for one model (version) serving in one deployment: what it is, what data trained it,
who validated and approved it, what documents exist, what happened to it over a period
(deployments, decision-rule changes, monitoring) and that nobody edited the package afterwards.
Today that evidence is scattered (model card PDF, approvals tab, audit-log export, drift reports)
and the audit log is only "append-only by convention".
Wording: "helps you produce the evidence your regulator/auditor asks for". No claim of compliance
with any regulator.

## What we build
1. **Evidence pack** = one ZIP per deployment (optionally a specific served version/pipeline) and a
   period (default: last 90 days). Built by a background job, stored, listed, downloadable.
2. **Evidence providers** (pluggable): each provider contributes files + a short status. Built in:
   `identity`, `model_card`, `fairness`, `drift`, `approvals`, `holdout` (backtests / holdout
   metrics), `decision_rules`, `deployments` (history, challengers), `monitoring`, `audit`.
3. **Integrity**: `manifest.json` lists every file with SHA-256 + size; `manifest.sig.json` holds
   the manifest SHA-256, an Ed25519 signature, the public key and its key id. Verification (page,
   REST, CLI command) answers "intact / altered (which files)".
4. **Tamper-evident audit log**: new `audit_logs` rows carry `chain_scope`, `chain_seq`,
   `prev_hash`, `entry_hash` (SHA-256 over a canonical JSON of the row). Verification endpoint.
5. REST, an MCP read tool (`list_evidence_packs`), UI (deployment "Evidence" tab + verify page), docs en+es.

## Pack layout
```
manifest.json            files[]: path, sha256, size, provider, description; pack metadata
manifest.sig.json        manifest_sha256, algorithm, key_id, public_key, signature, signed_at
README.txt               what the pack is, how to verify (command + page), the disclaimer (en or es)
identity/model_identity.json
documents/model_card.json, documents/model_card.pdf
validation/fairness.json, validation/holdout_evaluations.json
governance/approvals.json, governance/decision_rules.json
operations/deployments.json, operations/drift_reports.json, operations/monitoring.json
audit/audit_entries.json, audit/audit_chain.json   (entries of the period + chain verification + head hash)
providers.json           per provider: status ok | empty | failed, reason code, file count
```
Files a provider cannot produce are *listed with a reason* (never silently omitted).

### model_identity.json
workspace, deployment (id, slug, status, live_since), pipeline (id, name, version, family_id, model
id, algorithm, **artifact sha256 + size**), registered model version, trial id, run id, task,
hyperparameters (`pipeline.params`/`trial.params`), feature list (from fairness/explain/input
schema when stored), training data (data source id/name/kind, dataset version, **row count,
content hash/fingerprint**, last refresh), engine (`server_version`, python, sklearn, engine
version when importable), split / folds / seed, pipeline steps, metrics, who trained/promoted.

## Provider interface
`pycaret_server/evidence/providers.py`:
```python
@dataclass
class EvidenceContext:  # db, deployment, pipeline, trial, run, period_start, period_end, lang, user_id
@dataclass
class EvidenceFile:     # path, content: bytes, description
class ProviderOutput:   # files: list[EvidenceFile]; status: "ok"|"empty"; note: str|None

@evidence_provider("valreport", order=40, title={"en": "...", "es": "..."})
def provide(ctx: EvidenceContext) -> ProviderOutput: ...
```
Registration is a decorator on import. Wave-10 siblings (valreport, validator, fairness2,
reasoncodes) add one module each that calls the decorator and add it to the single tuple
`BUILTIN_MODULES`/`pycaret_server/evidence/__init__.py::load_providers()` (one line per sibling at
integration; a provider that raises is recorded as `failed` and never aborts the pack). Provider
paths must be relative, `..`-free and unique (checked by the builder); size cap per file 25 MB,
per pack 200 MB (`evidence_pack_max_mb`).

## Signing
`cryptography` is already a dependency (Fernet), so Ed25519 is used. The private key is derived
(HKDF-SHA256, info `mlflow-es/evidence/v1`) from `PYCARET_EVIDENCE_SIGNING_KEY` when set (base64
32 bytes, recommended in production), else from `PYCARET_SECRETS_KEY`, else the JWT secret
(dev only). `key_id` = first 16 hex of SHA-256 of the raw public key. `GET /evidence/public-key`
publishes it so the auditor can pin it. Limits (documented): a pack verified against the key
embedded in the pack proves *internal consistency* (nobody edited files after signing) but
not authenticity; authenticity needs the key id compared with the one the server publishes (the
verify endpoint reports `key_matches_server`). Rotating the secret changes the key id; old packs
remain internally verifiable and report `key_matches_server=false` with the note "signed with a
previous key".

## Audit-log hash chain
New nullable columns on `audit_logs`: `chain_scope` (workspace id or `_global`, kept even if the
workspace is deleted), `chain_seq` (1..n per scope), `prev_hash`, `entry_hash`; unique
`(chain_scope, chain_seq)`. A SQLAlchemy `before_flush` hook (global, covers the middleware,
`record_event` and the 5 direct writers) assigns id/created_at, links the row to the tail of its
scope and computes `entry_hash = sha256(canonical_json(fields + prev_hash + seq + scope))`.
Postgres: `pg_advisory_xact_lock` per scope serialises writers; SQLite is single-writer. A lost
race (unique violation) is retried once by recomputing the tail inside the same flush
(best effort: the middleware never breaks a request).
**Not retroactive**: rows that exist at upgrade keep NULL chain columns; the chain starts at the
first row written after the migration (documented in the verify response: `unchained_rows`).
Verification (`GET /workspaces/{id}/audit-chain/verify`, admin): walks the scope in order and
reports `ok | broken`, first bad seq and reason (`hash_mismatch`, `link_mismatch`, `gap`).
Retention deleting the oldest rows is allowed: the first remaining row is the anchor
(`verified_from_seq`). Nulling of `user_id` / `workspace_id` by FK `SET NULL` (user or workspace
deleted) is tolerated (a verified variant with those nulled counts as `relinked`, not broken).
Known limit: deleting the *tail* is invisible to the chain alone; the evidence pack records the
chain head (`seq` + hash) at generation time inside the signed manifest, so later truncation
is detectable against an older pack.

## Data model
`evidence_packs`: id, workspace_id, deployment_id (FK cascade), pipeline_id, period_start/end, lang,
status (`queued|running|succeeded|failed`), job_id, stored_path, size_bytes, sha256 (zip),
manifest_sha256, key_id, file_count, chain_head (JSON), providers (JSON), error_code,
requested_by, started_at, finished_at, timestamps. Files under
`artifact_dir/evidence/<workspace>/<id>.zip`. Migration chains after `f1a3c5e7b9d2`.

## REST (tag `evidence`)
- `POST /deployments/{id}/evidence-packs` (202) body `{pipeline_id?, period_start?, period_end?, lang}`; rate limit 6/h per user; one active pack per deployment at a time (`evidence_pack_in_progress`).
- `GET /deployments/{id}/evidence-packs`, `GET /evidence-packs/{id}`, `GET /evidence-packs/{id}/download` (audited).
- `POST /evidence/verify` (multipart `file`, <= cap): `{status: intact|altered|invalid, signature, key_matches_server, files:{ok,modified[],missing[],extra[]}}`.
- `GET /evidence/public-key`, `GET /workspaces/{id}/audit-chain/verify`.
Access: workspace owner/admin (+ a future `validator` role name, already accepted) and superusers; viewers/editors get 403 `evidence_role_required`. Demo accounts refused. Generation, download, deletion and failed verification attempts write audit events (`evidence.generate`, `evidence.download`, `evidence.verify`). The job itself writes a SYSTEM event on completion.
Verify CLI (no server needed for integrity): `python -m pycaret_server.evidence.verify pack.zip [--public-key key_id]` exits 0 intact / 1 altered.

## UI
Deployment page: new tab "Evidence" (`evidence`): intro + disclaimer, period picker (30/90/365 days /
custom dates), "Generate evidence pack" button, list of packs with status, size, key id, Download
and "Verify" actions; polls while a pack is queued/running. Page `/evidence/verify`: drop a ZIP,
get intact/altered with the list of files. HelpTips on "manifest", "signature", "audit chain". en+es.

## MCP
`list_evidence_packs(deployment_id)` read tool (scope `read`): id, status, period, size, sha256,
key id, created_at. Download is deliberately not exposed (binary, audited, role-restricted).

## Not doing
No PDF "executive summary" of the pack; no external timestamping (RFC 3161) / notarisation; no
backfill of the chain; no auto-scheduled packs; no claims of regulatory compliance; no LLM text.

## Open questions
Does the `validator` role land with the `validator` branch? Accepted by name here (no migration).

## As built (deviations from the plan above)
- Hash covers the row's fields to the *second* (MySQL DATETIME drops fractions) and a plain copy of
  the actor (`chain_actor`, no FK) instead of `user_id` / `workspace_id`, so the FK `SET NULL` of a
  deleted user or workspace never breaks the chain. Extra column: `chain_actor`.
- SQLite writers take `BEGIN IMMEDIATE` before reading the chain tail (Postgres: advisory lock).
- Verify has a 4th status `unverified_key` (consistent, validly signed, key is not the server's
  current key; CLI exit 3). `intact` is only reported for a matching key or when no key to compare.
- `evidence_pack_too_large` / `evidence_pack_failed` are stored as the pack's `error_code` and shown
  from the error catalogue; `POST /evidence/verify` needs only the `read` API-key scope.
- The `/evidence/verify` page is reached from the Evidence tab (no user-menu entry, to leave the
  shared shell untouched until integration).
- Registering a provider from another wave branch: add a module with `@evidence_provider(...)` and
  append its dotted name to `PROVIDER_MODULES` in `pycaret_server/evidence/__init__.py`.
