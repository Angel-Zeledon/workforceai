# Security audit: PyCaret Studio v2 server surface

- Branch `feat/studio-v2`, HEAD `38ee22fa`. Read-only review, 2026-11-13.
- Scope: `services/api/pycaret_server` (api/, auth, ratelimit, billing, datasources, llm, storage, plots) plus the T33 step in `packages/engine/pycaret/steps/`.
- Paths are relative to `services/api/pycaret_server/` unless they start with `packages/` or `compose.yml`.
- Every finding below was confirmed by reading the code. Speculative items were dropped. No tests were run.

## Summary

| Severity | Count |
|---|---|
| Critical | 2 |
| High | 5 |
| Medium | 11 |
| Low | 16 |

The findings are grouped into five fix packages that touch mostly disjoint files, so they can be assigned to parallel agents:

| Package | Area | Main files | IDs |
|---|---|---|---|
| **P-DC** | Data connectors, data sources, file reads | `api/connections.py`, `api/data_sources.py`, `datasources/*`, `api/plots.py` (`_load_dataset_frame`), `storage/purge.py` | DC-1 … DC-8 |
| **P-AZ** | Workspace write authorization, admin gating, deployments, registry | `api/deployments.py`, `api/registry.py`, `api/governance.py`, `api/queue_admin.py`, `api/monitoring.py`, `api/external_deployments.py`, `api/pipeline_templates.py`, `api/batch_predictions.py`, `api/git_repos.py`, `api/llm.py` (review/drift routes only) | AZ-1 … AZ-5 |
| **P-AU** | Authentication, audit log, secrets hygiene, config | `api/auth.py`, `auth/deps.py`, `audit.py`, `api/api_keys.py`, `compose.yml`, `config.py`, `app.py`, `worker.py` | AU-1 … AU-10 |
| **P-LL** | LLM settings and consultations | `api/llm.py` (settings), `llm/schemas.py`, `llm/router.py`, `llm/consultations/*` | LL-1 … LL-5 |
| **P-FL** | Engine text step, file parsing, misc storage | `packages/engine/pycaret/steps/text.py`, `batch_predictions.py`, `api/backup.py`, `api/plots.py` (cache/temp only) | FL-1 … FL-6 |

**Overlap to coordinate:**
- AZ-1 adds a write-role helper used by `connections.py` and `data_sources.py`. P-DC should either use that helper or land after P-AZ.
- DC-2 and AZ-1 both touch `git_repos.py` create and patch.

**Checked and found OK:**
- **Stripe billing (T28):**
  - Webhook signature is verified on the capped raw body, and event ids are deduplicated, including under concurrent deliveries.
  - Out-of-order events are ignored. The plan is derived only from Price ids, and the subscription is re-fetched and must match the stored customer.
  - Checkout and portal are limited to owner/admin, and their redirect URLs are built on the server.
- **Password reset (T25):** 256-bit token stored as SHA-256 with a 30-minute TTL. It is single use (conditional UPDATE), older tokens are invalidated, and sessions are revoked. The response is identical for known and unknown emails, and the link is built from the configured base URL, not the Host header.
- **Rate limiter (T37):** atomic Redis Lua with an in-memory fallback. X-Forwarded-For is trusted only for configured hops, and IPv6 is grouped by /64.
- **JWT:** the algorithm is pinned and the `typ` claim is checked.
- **SQL guard and identifiers:**
  - Strict lexer, single statement per query, read-only transaction with a timeout.
  - Identifier quoting refuses the quote character, and BigQuery names are checked by regex.
  - Connection URLs are built with `URL.create` and MySQL `local_infile` is off.
- **Project roles (T27):**
  - Comments, project members, ensembles, runs, trials, plots (including the anomaly plot), pipeline specs and steps, experiments, projects, analyses and notebooks are correctly gated.
  - So are recommendation dismissals, drift alerts, retraining, schedules, webhooks, members and workspaces, plus the LLM `suggest-pipeline` route.
- **T34 assistant output:** schema- and catalogue-validated (`sanitize_suggestion`) before it becomes steps.
- **T29 anomaly-plot cache:** the path comes from the trial id in the DB, a `kind` validated against the registry, and the artifact hash. Each write uses its own temp file.
- **Uploads:** 64 MB streamed cap, UUID object keys, and a traversal guard in `LocalFsObjectStore`.
- **Pickles:** no route loads a user-supplied pickle. `joblib.load` only reads server-written `stored_path`s.

---

## P-DC: Data connectors and data sources

### DC-1: Critical. Any member can read arbitrary server files through a forged upload path in a connector config

- **Where:**
  - Entry point A: `api/connections.py:342-352`. `create_connection` accepts any kind in `list_kinds()`, which includes `csv_upload`, `excel_upload` and `parquet_upload`. The caller's `config` is stored as given (`config=dict(payload.get("config") or {})`). `preview_connection` (`:488-493`) and `register_datasource_from_connection` (`:426`, `:437`) then pass that config to the upload driver.
  - Entry point B: `api/data_sources.py:472`. `register_connector` stores `config` verbatim for any registrable kind. `api/plots.py:208-218` (`_load_dataset_frame`, reached from `render_eda_plot` at `plots.py:524-549`, which only checks membership) calls `read_upload_bytes(cfg)` without checking `ds.kind`.
  - Sink: `datasources/uploads.py:71` takes `path`, `stored_path` or `uri` from the config. `:94-96` turns a bare path or `file://` URI into a `Path` with no containment check. `:118` calls `p.read_bytes()`. Any `s3://` key falls through to `get_object_store().get_bytes(uri)`.
- **Problem class:** path traversal and arbitrary file read.
  - A workspace member points a data source or connection at a server path or bucket key. Preview, EDA and profile responses then return its contents parsed as CSV: column names, sample rows and value counts.
  - Targets include env/config files holding the JWT secret, Fernet key, Stripe and DB credentials, the SQLite DB, and other tenants' uploads and artifacts in the shared bucket.
  - With public sign-up, a self-registered user is admin of their own workspace, so this is reachable by anyone who can register.
- **Fix:**
  1. Reject the upload kinds in `create_connection` and `register_connector`, and strip `path`, `stored_path` and `uri` from every user-supplied config.
  2. In `_load_dataset_frame`, read bytes only when `ds.kind` is an upload kind, as `runs/dispatch.py` and `api/llm.py` already do.
  3. In `uploads.upload_uri` and `local_file`, accept only server-issued locations: `file://` resolved under `artifact_dir/data-sources/`, `s3://<bucket>/data-sources/`, or the bundled samples directory.

### DC-2: Critical. Secrets can be bound to an attacker-chosen endpoint, including across workspaces

- **Where:**
  - `api/connections.py:352` stores `secret_id=payload.get("secret_id")` unchecked. `_resolve_secret` (`:452-461`) and `list_connection_tables` (`:381`) then call `db.get(Secret, c.secret_id)` with no workspace comparison.
  - `api/connections.py:745-771` (`resolve_datasource_secret`) reads `config["connection_id"]` from a DataSource (user-supplied through `register_connector`, `api/data_sources.py:472`) and decrypts that connection's secret without checking `Connection.workspace_id == ds.workspace_id`.
  - Consumers that send the secret include:
    - profile (`api/data_sources.py:614`), refresh (`api/connections.py:628`), analyses (`api/analyses.py:107`) and the worker (`worker.py:280`, `:364`);
    - `datasources/http_driver.py:58-64`, which places the secret in a request header to the config's URL.
  - `api/git_repos.py:115` (create) and `:142` (patch) accept `secret_id` the same way, and `git/service.py:138` decrypts it as the push PAT for a caller-chosen repo URL.
- **Problem class:** credential exfiltration and cross-tenant IDOR.
  - Within a workspace, any member, viewers included, can pair a listed secret id with a host or URL they control. The plaintext credential is then delivered there on test, preview, profile or refresh, which defeats the "never echoed" design.
  - Across workspaces, a known connection or secret id (for example kept by a former member) is enough, because no lookup compares workspaces.
- **Fix:**
  1. Require `Secret.workspace_id` and `Connection.workspace_id` to equal the owning workspace, both on write and again in every resolve function.
  2. Never accept `connection_id` from user config. Set it only in `register_datasource_from_connection`.
  3. Derive host and URL from the Connection at read time, not from the DataSource config, so a secret only reaches its own connection's endpoint.
  4. Restrict binding a secret, or changing the host or URL of a connection that has one, to admins or the secret's creator.

### DC-3: High. SSRF through the HTTP driver, SQL hosts and the BigQuery `token_uri`

- **Where:**
  - `datasources/http_driver.py:141` takes a free `method`, and `:153-157` and `:178-191` send `client.request(method, cur_url, headers=headers, ...)` to any http(s) URL with caller-chosen headers.
  - `datasources/_sql_common.py:42-58` (`checked_host`) only checks host syntax.
  - BigQuery service-account JSON is user-supplied, so its `token_uri` is too.
- **Problem class:** server-side request forgery.
  - The API server or worker can be made to call loopback, RFC1918 addresses or cloud metadata, adding provider metadata headers if needed.
  - JSON-array responses come back as preview or profile rows. SQL connect errors ("could not reach" vs "authentication failed") act as an internal port scanner.
- **Fix:**
  - Resolve the host and refuse private, loopback, link-local, multicast and metadata ranges. Pin the resolved IP for the request so DNS rebinding cannot swap it, and re-check on every redirect and pagination hop.
  - Allow only GET (or an admin-set list of methods) and drop hop-by-hop and metadata headers.
  - Add an operator allowlist (`Settings`) for internal hosts that are actually wanted.
  - Require `token_uri == https://oauth2.googleapis.com/token`.

### DC-4: High. BigQuery falls back to the server's own GCP identity

- **Where:** `datasources/bigquery_driver.py:59-62` runs `return bigquery.Client(project=project_id)` when no secret is linked.
- **Problem class:** confused deputy. A member creates a BigQuery connection without a secret and a project id of their choice. Browse, preview and register then run as the deployment's workload identity, which can read data that identity can reach (operator or other-tenant datasets) and bills it.
- **Fix:** require a secret by default. Put Application Default Credentials (ADC) behind an operator setting (for example `PYCARET_BIGQUERY_ALLOW_ADC=false`) with an allowlist of projects.

### DC-5: Medium. Forged upload URIs turn data-source and workspace deletion into arbitrary object deletion

- **Where:**
  - `api/data_sources.py:969-978` calls `delete_upload(ds.config)` for upload kinds, and `datasources/uploads.py:236-244` deletes the URI.
  - `storage/purge.py:53-55` collects `upload_uri(ds.config)` for every DataSource regardless of kind, and `:103-110` deletes `s3://` URIs unconditionally.
- **Problem class:** integrity and availability. Using the DC-1 primitive, deleting a data source or one's own workspace removes any bucket key or file under `artifact_dir` that the config names, for example another tenant's upload or `pipeline.pkl`.
- **Fix:** covered mostly by DC-1. In addition, delete only keys that match `data-sources/<uuid>.<ext>` and that were recorded server-side as created by this workspace. In `purge.py`, collect only upload kinds.

### DC-6: Low. Connector configs, including static HTTP auth headers, are returned to every member

- **Where:** `api/connections.py:301` (`"config": dict(c.config or {})`), `api/data_sources.py:109` (`_serialise`), and `api/connections.py:571` and `:596`.
- **Problem class:** information disclosure. HTTP `headers` often carry API tokens. Dataset `sample_rows` (real rows) also go to viewers who cannot run SQL.
- **Fix:** redact header values and other sensitive keys in the serialisers, and gate sample rows on `SQL_RUN_ROLES`.

### DC-7: Low. Raw read errors are returned to the client

- **Where:** `api/data_sources.py:584` (`f"could not read CSV: {exc}"`) and `datasources/uploads.py:125` (`f"could not read upload at {uri!r}: {exc}"`).
- **Problem class:** information disclosure (internal paths, bucket names, storage errors). It also helps probe for files in DC-1.
- **Fix:** return a generic message and log the detail, as `safe_driver_error` does elsewhere.

### DC-8: Low. Connector sources bypass dataset quotas and memory bounds

- **Where:**
  - `billing/plans.py:171-185` counts only upload `size_bytes`.
  - `datasources/http_driver.py:238` has no byte cap on responses.
  - Table-mode `read_full` in `datasources/postgres_driver.py:412-414` (and the same in the other SQL drivers) has no row cap or statement timeout.
- **Problem class:** resource exhaustion and plan bypass.
- **Fix:** add a streaming byte cap to the HTTP driver, apply `sql_query_max_rows` and the session guards in table mode, and count materialised snapshot sizes toward storage.

---

## P-AZ: Workspace write authorization and admin gating

### AZ-1: Medium. Read-only workspace roles (`viewer`, `service_account`) can write workspace-scoped resources

- **Where:** these handlers check only `_require_access` (membership):
  - **Deployments:** `api/deployments.py:334` (delete pipeline), `:366` (create deployment), `:443` (deploy version), `:556` (delete), `:581` (rollback).
  - **Registry:** `api/registry.py:118` (create), and `_model_access` used by `:160` (delete), `:217` (status) and `:257` (request-promotion).
  - **Governance:** `api/governance.py:86` (create workflow), `:131` (approve).
  - **Data:** `api/data_sources.py:241, 310, 377, 444, 969` (upload, register, delete); `api/connections.py:252, 283, 337, 540` (secrets and connections, create and delete).
  - **Batch and monitoring:** `api/batch_predictions.py:114`; `api/monitoring.py:88, 131, 156` (alert rules).
  - **Templates:** `api/pipeline_templates.py:96` (create), `:158` (delete, through `_template` at `:74`).
  - **External deployments:** `api/external_deployments.py:165-170` (`_get_for_user`), used by delete `:277`, rotate-key `:292` and revoke-key `:310`. A viewer can rotate the ingestion key, which both locks out the customer's real ingestion and gives the viewer a key to inject fake predictions.
  - **Git repos:** `api/git_repos.py` create, patch and delete.
  - **LLM:** `api/llm.py:257, 286, 346` (paid provider calls).
- **Problem class:** privilege escalation against the documented T27 contract ("read-only workspace roles"). A viewer, or a leaked service-account key, can delete or roll back production deployments, promote models, approve governance workflows, delete datasets, and swap secrets. `drift_alerts.py:363` and `projects.py:66` already block these roles correctly.
- **Fix:** add a shared `require_workspace_writer(user, db, workspace_id)` that refuses `READ_ONLY_WORKSPACE_ROLES`, and apply it to every workspace-scoped POST, PUT, PATCH and DELETE. Add a test that sweeps every mutating route as a viewer.

### AZ-2: High. Deployments in `api-key` or `public` mode serve any authenticated user from any workspace

- **Where:** `api/deployments.py:643-644`: `if d.auth_mode == "workspace": _require_access(...)`. The modes `"api-key"` and `"public"` are accepted at `:375` and `:454`, but no per-deployment key is ever checked. Routes: `predict` (`:738`) and `predict_via_alias` (`:760`).
- **Problem class:** cross-tenant broken access control. Any user of the installation (with public sign-up, anyone) can run another tenant's model. Each call also writes PredictionLog and metric rows into the victim's monitoring, which poisons drift and performance.
- **Fix:** implement and enforce a deployment-scoped key for `api-key` mode. Treat unknown modes as `workspace`. Allow `public` only behind an admin opt-in with rate limits and no prediction logging by default.

### AZ-3: Medium. `/admin/queues`, `/admin/workers` and `/admin/system` are open to every authenticated user

- **Where:** `api/queue_admin.py:28`, `:70` and `:100` take only `user: CurrentUser  # noqa: ARG001`. `:129` returns `settings.redis_url`, and `:124` returns the raw exception text.
- **Problem class:** information disclosure. Any user can read the Redis URL (with its password, if one is set), installation-wide queue and worker data across tenants, and the GPU inventory.
- **Fix:** depend on `require_admin` (superuser) and mask the userinfo part of the URL.

### AZ-4: Medium. Direct registry promotion bypasses the approval workflow

- **Where:** `api/registry.py:217-252`. `set_version_status` sets `"production"` after only `_model_access`. The requester also chooses `required_approvals` on the workflow.
- **Problem class:** governance bypass. Any member can put a model into production without the N-signature review.
- **Fix:** require an approved `ApprovalWorkflow` or an admin role for a move to `production`. Enforce a minimum `required_approvals` from workspace settings.

### AZ-5: Medium. LLM deployment review and drift analysis expose private-project run data

- **Where:** `api/llm.py:536` checks only workspace membership. `:555` puts `origin_run.snapshot` and the leaderboard into the prompt. `:558-566` saves the consultation without a `project_id`, so the project filters in `list_consultations` (`:800`) and `get_consultation` (`:821`) do not apply, and the stored `prompt` is returned. `analyze_drift` (`:598`) follows the same pattern.
- **Problem class:** IDOR and data leakage across project boundaries when `project_default_role=none` or projects are restricted.
- **Fix:** resolve the origin run's project, call `require_run_role(..., "viewer")` before building the prompt, and store `project_id` on the consultation.

---

## P-AU: Authentication, audit and secrets hygiene

### AU-1: High. The audit log stores workspace secrets and webhook signing secrets in plaintext

- **Where:** `audit.py:62-76`. `SCRUB_FIELDS` matches only exact names (`password`, `token`, `api_key`, …). Request bodies are persisted after `_scrub` (`audit.py:186-200`, `:274`), but these fields slip through:
  - `value` on `POST /workspaces/{id}/secrets` (`api/connections.py:254`);
  - `secret` on webhooks (`api/webhooks.py:53`, `:61`);
  - webhook URLs such as Slack hooks;
  - connection `config.headers`.
- **Problem class:** sensitive data at rest. A credential that is Fernet-encrypted in `secrets` sits in clear in `audit_logs.payload`. Workspace admins can read it through `GET /workspaces/{id}/audit-logs`, and so can anyone with a DB dump or backup.
- **Fix:**
  - Do not persist request bodies for secret-bearing routes (`/secrets`, `/webhooks`, `/connections`, `/llm/settings`), or switch to an allowlist of loggable fields.
  - At minimum add `value`, `secret`, `secret_value`, `private_key`, `credentials`, `credentials_json`, `authorization` and `headers`.
  - Ship a migration that redacts existing rows.

### AU-2: High. The quick-start compose file ships a known JWT secret that the prod guard does not recognise

- **Where:**
  - `compose.yml:41`: `PYCARET_JWT_SECRET: ${PYCARET_JWT_SECRET:-dev-only-jwt-secret-CHANGE-IN-PROD}`.
  - `compose.yml:42-44` default to `PYCARET_ENVIRONMENT=dev` and `PYCARET_ALLOW_PUBLIC_SIGNUP=true`, with port 8020 published on all interfaces (`:29`).
  - `config.py:381` rejects only the in-code `_DEV_JWT_SECRET`. The compose string is 34 characters long, so it also passes the length check when the environment is `prod`.
- **Problem class:** hard-coded credential. Anyone who reads the public repo can forge access tokens for any user id on a compose-based install. User ids appear in member lists, comments and `created_by` fields. That gives full takeover, including superusers.
- **Fix:**
  - Have the entrypoint generate and persist a random JWT secret, as it already does for the Fernet key.
  - Make the guard reject strings containing `dev-only` or `CHANGE` (a denylist), and warn at startup in any environment.
  - Default public sign-up to false in compose.

### AU-3: Medium. Password reset and change do not cut off API keys or live access tokens

- **Where:** `api/auth.py:319-327`. `_revoke_sessions` only touches `UserSession` rows, and it is called from reset (`:671`) and change-password (`:352`). `auth/deps.py:96-108` accepts any unexpired JWT, and `:44-74` accepts any non-revoked API key.
- **Problem class:** incomplete session invalidation. After an account takeover, the attacker's API keys survive the victim's reset indefinitely, and the attacker's access token survives for up to `access_token_ttl_minutes`.
- **Fix:** revoke, or at least list and offer to revoke, API keys on reset. Add a token-version or `password_changed_at` claim and check it in `get_current_user`.

### AU-4: Medium. API key `scopes` and `workspace_id` are stored but never enforced

- **Where:** `api/api_keys.py:124-126` stores both fields without validation. `auth/deps.py:44-74` returns the full `User`, and nothing reads `.scopes`.
- **Problem class:** false least privilege. A "read-only" or workspace-scoped CI key carries the user's full rights. This predates the effort, but it is in the auth surface.
- **Fix:** enforce scopes and workspace in the auth dependency and the role helpers. Until then, reject non-empty `scopes` and `workspace_id` on create.

### AU-5: Low. Login response time reveals whether an account exists

- **Where:** `api/auth.py:200-204` returns 401 before bcrypt runs when the user is unknown.
- **Fix:** run `checkpw` against a fixed dummy hash on that path.

### AU-6: Low. Sign-up confirms registered emails

- **Where:** `api/auth.py:138-140` returns 409 "an account with this email already exists".
- **Fix:** return a generic 202 and send an "already registered" email instead. This matters less once AU-2 turns sign-up off by default.

### AU-7: Low. Anyone can lock a chosen account out of login

- **Where:** `api/auth.py:192-198` applies the per-email limit (5 per 60 s) before the password is checked, whatever the IP.
- **Fix:** count failures only, or key on (email, IP) and add a looser global per-email cap.

### AU-8: Low. Refresh tokens have no reuse detection

- **Where:** `api/auth.py:247-248` answers a rotated (revoked) token with a plain 401.
- **Fix:** when a revoked refresh token is presented, revoke the whole token family or all of the user's sessions.

### AU-9: Low. `/readyz` returns raw database errors without authentication

- **Where:** `app.py:281` returns `"detail": str(exc)[:200]`.
- **Fix:** return a fixed string and log the detail on the server.

### AU-10: Low. The worker logs the full Redis URL

- **Where:** `worker.py:464` and `:469` log `redis=%s`.
- **Fix:** mask the userinfo part before logging.

---

## P-LL: LLM settings and consultations (T34)

### LL-1: Medium. The stored LLM API key can be exfiltrated by changing `base_url`

- **Where:** `api/llm.py:208-211`. When `api_key` is omitted, the existing key is kept while `base_url` is overwritten. The providers then send the key to that URL (`llm/providers/anthropic_provider.py:40-41`, `openai_provider.py:41-42`).
- **Problem class:** credential exfiltration by an admin-class role, including `project_admin`, who is not otherwise allowed to read the key (the API exposes only `has_api_key`).
- **Fix:** clear the stored key, or require it to be re-entered, whenever `base_url` or `provider` changes.

### LL-2: Medium. SSRF through the LLM `base_url`, with error text reflected back

- **Where:**
  - `llm/schemas.py:61` declares `base_url: str | None = None` with no validation.
  - Errors are returned at `llm/router.py:213` (`f"{type(exc).__name__}: {exc}"`) and stored at `:137`.
  - Any user can create a workspace and be its admin (`api/workspaces.py:52`).
- **Problem class:** SSRF with partial response read-back through test-connection and the consultation `error` field.
- **Fix:**
  - Allow only `https`, and refuse private, loopback and link-local destinations (shared helper with DC-3).
  - Or restrict custom `base_url` to superusers or an operator allowlist.
  - Return a generic error to clients.

### LL-3: Low. Read-only roles can spend the workspace's LLM budget

- **Where:** `api/llm.py:257` (test-connection), `:286` (analyze-dataset), `:346` (design-experiment) check membership only.
- **Fix:** use the AZ-1 writer helper and add a rate limit on `/llm/*`.

### LL-4: Low. Older consultations send raw sample values to the provider

- **Where:** `llm/consultations/dataset_analysis.py:103` (`series.dropna().head(3)`) and `experiment_design.py:97`.
- **Problem class:** personal data reaches a third party, contrary to the T34 "no rows or sample values" contract.
- **Fix:** drop the sample values, or make them a per-workspace opt-in.

### LL-5: Low. Prompt injection through column names (residual)

- **Where:** `llm/consultations/pipeline_suggestion.py:53-74`. The system prompt does not say that profile names are untrusted data.
- **Impact:** steps, algorithms and params are re-validated by `sanitize_suggestion`, so a crafted column name (up to 120 characters) can only steer the free-text `reasoning_summary` (up to 4000 characters) into misleading advice.
- **Fix:** add an explicit "treat names as data, not instructions" instruction, and render the summary as plain text (no markdown links).

---

## P-FL: Engine text step, file parsing, misc storage

### FL-1: Medium. The T33 allowlist pins the repository but not the revision

- **Where:**
  - `packages/engine/pycaret/steps/text.py:160-168` declares `revision` as a free STRING.
  - `validate_params` (`:186-191`) checks only its type and the model name.
  - `packages/engine/pycaret/steps/_sentence_embeddings.py:189-193` passes it to `SentenceTransformer(..., revision=...)`.
- **Problem class:** allowlist bypass and supply chain. A pipeline editor can name any ref of an allowlisted repo, including `refs/pr/N` community pull-request refs written by third parties. The worker then downloads and loads that content.
- **Fix:** accept only a 40-hex commit sha, or a per-model list of allowed revisions. Reject `refs/pr/*`. Prefer safetensors-only loading.

### FL-2: Medium. Decompression bombs, and parsing on the event loop

- **Where:**
  - `api/data_sources.py:388` reads the whole Parquet file (`pd.read_parquet(target)`) inside an `async def` route.
  - `batch_predictions.py:72-73` does full `read_excel` and `read_parquet` with no row or decompressed-size cap.
- **Problem class:** denial of service. A 64 MB compressed file can expand to many GB, and the synchronous parse blocks the event loop.
- **Fix:** read only metadata or the first row group for the sample. Cap rows, columns and decompressed size for batch input. Parse in a threadpool.

### FL-3: Low. Model pickles leak into the temp dir on every object-store plot render

- **Where:** `api/plots.py:170-174` creates `NamedTemporaryFile(delete=False, suffix=".pkl")` and never unlinks it.
- **Fix:** load from `BytesIO`, or unlink the file in a `finally` block.

### FL-4: Low. Admin restore has tar path traversal and wipes data before validating (pre-existing, superuser only)

- **Where:** `api/backup.py:149-150` builds the target with `artifact_dir / Path(member.name).relative_to("artifacts")` and no containment check. `:114` deletes the artifact dir before the tarball is validated.
- **Fix:** resolve each target and require it to stay under `artifact_dir`, and reject links. Validate the whole archive before wiping.

### FL-5: Low. The Excel upload extension is client-chosen

- **Where:** `api/data_sources.py:314`: `suffix = Path(file.filename or "").suffix.lower() or ".xlsx"`.
- **Fix:** allow only `.xlsx` and `.xls`.

### FL-6: Low. The anomaly-plot cache is never purged

- **Where:**
  - `api/plots.py:347-355` writes `artifact_dir/plot-cache/<trial_id>/…`.
  - `storage/purge.py:38-93` (workspace erasure) does not collect it.
  - Nothing else deletes it (grep for `plot-cache` finds only `plots.py`).
- **Problem class:** data retention. Row-level anomaly scores and feature values derived from customer data survive workspace deletion.
- **Fix:** delete `plot-cache/<trial_id>` when a trial or workspace is deleted, or key the cache under a workspace prefix that purge already removes.
