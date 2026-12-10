# Task DEVAPI report: REST API as a public product

Branch `feat/studio-v2-devapi` (worktree `.worktrees/sv2-devapi`). Server side only.
Commits: listed at the end of this file.

## Contract notes for the SDK / MCP agent (sv2-sdkmcp)

- **Base path:** `/api/v1` (hosted: `https://app.mlflow.es/api/v1`). Routes were already
  versioned, so no alias was needed. Stability: additive-only inside v1 (clients must
  ignore unknown fields); breaking changes ship as `/api/v2` with v1 kept >= 6 months.
- **Schema:** `GET /api/v1/openapi.json` (public; also `/openapi.json`). Docs at
  `/api/docs` and `/api/redoc` (root `/docs`, `/redoc` kept). Every operation has a tag
  and a summary. `operationId`s are FastAPI defaults (`<func>_<path>_<method>`), not
  curated: do not treat them as stable names.
- **Auth header:** `X-API-Key: pck_...` (preferred). `X-PyCaret-Key` is still accepted
  (the existing `packages/sdk-python` client sends it; switch to `X-API-Key`).
  `Authorization: Bearer <jwt>` wins if both are sent. Security schemes in the spec:
  `ApiKeyAuth`, `BearerAuth` (plus `LegacyApiKeyAuth` for the old header).
- **Scopes:** `read`, `write` (implies read + predict), `predict` (inference only),
  `admin` (only a superuser can mint it; needed for `/admin/*`). `scopes: null` means
  read + write + predict. A key cannot mint keys (`POST /auth/api-keys` is session-only),
  so the SDK cannot offer "create key" when it holds only an API key; list (`GET`) and
  revoke (`DELETE`) work.
- **Errors:** always JSON `{"detail": <string> | [{loc, msg, type}]}`. 401 = missing,
  bad, expired or revoked credential (`WWW-Authenticate: Bearer`); 403 = scope or role.
  Scope 403s read `this API key lacks the required scope ('write')` or
  `this endpoint needs an interactive session; API keys are not accepted`. 404 = absent
  or not visible; 409 = state conflict; 422 = validation; 429 = rate limited.
- **Rate limits:** per key, default 600 per 60 s. Every API-key response carries
  `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset` (seconds until a
  slot frees up); a 429 adds `Retry-After` (seconds). Sessions are not counted. Back off
  on `Retry-After`.
- **Idempotency:** the `Idempotency-Key` header works on `POST /experiments/{id}/runs`
  and `POST /deployments/{ref}/batch` (<= 255 chars, remembered 24 h). A replay returns
  the same resource in its current state, with `Idempotent-Replayed: true`. The same key
  with a different body is a 422; a duplicate that arrives while the first call is still
  running is a 409. The SDK should send one UUID per logical create and reuse it on
  retries. For batch jobs the key is bound to deployment + file name + options, not the
  file contents.
- **Pagination:** there is no uniform envelope. Most lists return a bare JSON array (the
  full collection). `limit`/`offset` exist on audit logs, drift alerts (object with
  `items` + `total`), retrain decisions (`items` + `total`), prediction logs, comments and
  admin users; batch-job, drift-report and consultation lists take `limit` only.
  `GET /runs/{id}/trials` (the leaderboard) returns `{"run_id", "items": [...]}` sorted by
  `rank`, with `is_best` on the winner.
- **Key flows:** upload `POST /workspaces/{ws}/data-sources/upload` (multipart `file`,
  `name`, `description?`) -> experiment `POST /projects/{p}/experiments`
  (`name, task, target, data_source_id`) -> run `POST /experiments/{e}/runs`
  (`plan: compare|create|setup`, `data_source_id`, `target`, `model_id?`, `plan_params`)
  -> `POST /runs/{id}/wait?timeout_s=60` (read scope; loop until terminal) -> leaderboard
  -> promote `POST /runs/{r}/trials/{t}/promote` (returns the pipeline `id`) -> deploy
  `POST /pipelines/{id}/deployments {endpoint_slug, auth_mode}` -> predict
  `POST /deployments/{slug}/predict {"rows": [...]}`, which returns
  `{predictions: [{index, prediction, probabilities?}], latency_ms, request_id, ...}`.
  Full curl walkthrough: `docs/api/README.md`.

## Gaps found and fixed

1. **Scope check was by HTTP method only.** Any non-GET counted as "write", so a `read`
   key could not `POST /runs/{id}/wait` (a pure read the SDK needs), and there was no way
   to make a key that can only serve predictions. Now one table
   (`pycaret_server/auth/scopes.py`) maps every route, and a new `predict` scope covers
   inference, batch jobs and the input schema.
2. **Keys could mint keys.** A full key could `POST /auth/api-keys` and so outlive its
   own revocation. It could also change the password, delete the account and open billing
   checkout or the billing portal. All of these are now session-only (403 for any key).
3. **Admin endpoints were reachable by keys.** `/admin/*` (users, backup/restore, queues,
   workers, system, audit logs) accepted any key belonging to a superuser. They now need
   the `admin` scope, which only a superuser can mint (422 otherwise).
4. **Keys inherited the superuser bypass.** A superuser's key crossed every tenant
   boundary (workspace lists, project access, inline `is_superuser` checks). For a key
   without `admin`, `is_superuser` is now cleared for that request only, via
   `set_committed_value`: it is never flushed and the DB keeps True (a test asserts
   this). Keys of regular users were already bounded by their memberships, because they
   resolve to the user and every existing workspace/project role check applies.
   Workspace-bound keys still fail closed (binding is not enforced yet); unchanged.
5. **No public docs in prod.** `/docs` and `/openapi.json` sat at the API root, which the
   web container's nginx does not proxy (those paths fell through to the SPA). They are
   now also served under `/api/`, which is proxied, so no infra change is needed. They
   are GET-only and expose the schema only.
6. **No per-key rate limit or headers, no idempotency, PyCaret/GitHub text in the
   OpenAPI.** All added or fixed (see the contract notes). The title is now
   "mlflow API" and the description was rewritten.

Auth-dependency footprint (for the EVERIFY merge): in `auth/deps.py` I changed only
the security objects (the `HTTPBearer` scheme name and two new `APIKeyHeader`s), the
`get_current_user` signature (two `Security` header params replace the single
`Header`), the API-key branch (`apply_api_key_policy(request, user, key)` replaces the
removed `_enforce_key_scopes`) and the 401 message. `_resolve_api_key` is untouched, so
verification gating can go in `_resolve_api_key` or right after user resolution without
a conflict. `API_KEY_SCOPES` moved to `auth/scopes.py`.

## Other changes

- Rebrand: `Settings.app_name` now defaults to `mlflow`; the reset email's subject,
  header and body; the mail sender fallback is `mlflow@localhost`, with display name
  `PYCARET_SMTP_FROM_NAME` (default `mlflow`) when `smtp_from` has none; alert
  email/Slack text; the `RunCreate.model_id` description. Not renamed: packages, env
  vars, the webhook `X-PyCaret-Event/-Delivery/-Signature` headers (customer
  integrations verify them) and the LLM prompts (internal; they describe the engine).
- The key CRUD routes moved from tag `auth` to `api-keys` (docs grouping only).
- New settings: `rate_limit_api_key` (600), `rate_limit_api_key_window_seconds` (60),
  `idempotency_ttl_seconds` (86400), `smtp_from_name`.
- The existing test `test_unknown_scopes_are_rejected[admin]` is unchanged and still
  gets 422 (a non-superuser asking for `admin`).
- No migration: idempotency records live in Redis (when `PYCARET_RUNS_BACKEND=redis`, as
  in prod) or in process memory.

## Not done / follow-ups

- The web `ApiKeysScreen` does not offer the `predict` / `admin` scopes yet. The server
  accepts them; this is UI work for the web agent.
- `operationId`s are not curated (the SDK should generate names from paths or tags).
- Pagination is not uniform. It is documented as it is; a cursor envelope would be a v2
  change.
- Workspace-bound keys are still refused. Enforcing the binding needs a request-scoped
  filter in every list query.

## Route -> required scope

Generated from the app: `required_scopes` for every route that depends on
`get_current_user` (240 method/route pairs, paths relative to `/api/v1`). `a / b` means
either scope is enough; `session` means API keys are refused. Routes without user auth
are not listed: signup, login, refresh, describe, catalogs, external-deployment ingest
(which has its own key), the Stripe webhook and health checks.

| Route | Scope |
|---|---|
| `GET /admin/audit-logs` | admin |
| `GET /admin/backup` | admin |
| `GET /admin/queues` | admin |
| `POST /admin/restore` | admin |
| `GET /admin/system` | admin |
| `GET /admin/users` | admin |
| `PATCH /admin/users/{user_id}` | admin |
| `GET /admin/workers` | admin |
| `DELETE /alert-rules/{rule_id}` | write |
| `PATCH /alert-rules/{rule_id}` | write |
| `POST /analyses/run-once` | write |
| `DELETE /analyses/{analysis_id}` | write |
| `GET /analyses/{analysis_id}` | read |
| `PATCH /analyses/{analysis_id}` | write |
| `GET /analyses/{analysis_id}/results` | read |
| `POST /analyses/{analysis_id}/run` | write |
| `POST /approvals/{approval_id}/approve` | write |
| `POST /approvals/{approval_id}/execute` | write |
| `POST /approvals/{approval_id}/reject` | write |
| `GET /auth/api-keys` | read |
| `POST /auth/api-keys` | session |
| `DELETE /auth/api-keys/{key_id}` | write |
| `POST /auth/change-password` | session |
| `DELETE /auth/me` | session |
| `GET /auth/me` | read |
| `PATCH /auth/me` | write |
| `GET /auth/me/export` | read |
| `GET /auth/me/notifications` | read |
| `PUT /auth/me/notifications` | write |
| `GET /batch-jobs/{batch_id}` | predict / read |
| `GET /batch-jobs/{batch_id}/download` | predict / read |
| `DELETE /comments/{comment_id}` | write |
| `PATCH /comments/{comment_id}` | write |
| `DELETE /data-sources/{data_source_id}` | write |
| `GET /data-sources/{data_source_id}` | read |
| `GET /data-sources/{data_source_id}/datasets` | read |
| `GET /data-sources/{data_source_id}/profile` | read |
| `GET /data-sources/{data_source_id}/recommendations` | read |
| `POST /data-sources/{data_source_id}/refresh` | write |
| `GET /datasets/{data_source_id}/plots/eda/{kind}` | read |
| `DELETE /deployments/{deployment_id}` | write |
| `GET /deployments/{deployment_id}` | read |
| `GET /deployments/{deployment_id}/drift-alerts` | read |
| `POST /deployments/{deployment_id}/drift-check` | write |
| `GET /deployments/{deployment_id}/drift-reports` | read |
| `POST /deployments/{deployment_id}/drift-reports` | write |
| `GET /deployments/{deployment_id}/drift-settings` | read |
| `PUT /deployments/{deployment_id}/drift-settings` | write |
| `GET /deployments/{deployment_id}/metrics` | read |
| `POST /deployments/{deployment_id}/metrics` | write |
| `GET /deployments/{deployment_id}/prediction-logs` | read |
| `GET /deployments/{deployment_id}/retrain-decisions` | read |
| `GET /deployments/{deployment_id}/retrain-settings` | read |
| `PUT /deployments/{deployment_id}/retrain-settings` | write |
| `POST /deployments/{deployment_id}/rollback` | write |
| `POST /deployments/{deployment_ref}/batch` | predict |
| `GET /deployments/{deployment_ref}/batch-jobs` | predict / read |
| `POST /deployments/{endpoint_slug}/predict` | predict |
| `POST /drift-alerts/{alert_id}/acknowledge` | write |
| `GET /drift-reports/{report_id}` | read |
| `DELETE /experiment-templates/{template_id}` | write |
| `GET /experiment-templates/{template_id}` | read |
| `PATCH /experiment-templates/{template_id}` | write |
| `GET /experiments/{experiment_id}/comments` | read |
| `POST /experiments/{experiment_id}/comments` | write |
| `GET /experiments/{experiment_id}/runs` | read |
| `POST /experiments/{experiment_id}/runs` | write |
| `GET /experiments/{experiment_id}/trials` | read |
| `DELETE /external-deployments/{external_id}` | write |
| `GET /external-deployments/{external_id}` | read |
| `DELETE /external-deployments/{external_id}/key` | write |
| `POST /external-deployments/{external_id}/rotate-key` | write |
| `POST /git-repositories/{repo_id}/publish` | write |
| `POST /inference/{workspace_id}/{model_name}/predict` | predict |
| `POST /llm/analyze-dataset` | write |
| `POST /llm/analyze-drift` | write |
| `GET /llm/consultations/{consultation_id}` | read |
| `POST /llm/consultations/{consultation_id}/decision` | write |
| `POST /llm/debug-run` | write |
| `POST /llm/design-experiment` | write |
| `POST /llm/explain-run` | write |
| `POST /llm/review-deployment` | write |
| `POST /llm/suggest-pipeline` | write |
| `DELETE /notebooks/{notebook_id}` | write |
| `GET /notebooks/{notebook_id}` | read |
| `PATCH /notebooks/{notebook_id}` | write |
| `GET /notebooks/{notebook_id}/content` | read |
| `PUT /notebooks/{notebook_id}/content` | write |
| `GET /notebooks/{notebook_id}/sessions` | read |
| `POST /notebooks/{notebook_id}/sessions` | write |
| `GET /pipeline-specs/family/{family_id}/versions` | read |
| `DELETE /pipeline-specs/{spec_id}` | write |
| `GET /pipeline-specs/{spec_id}` | read |
| `PATCH /pipeline-specs/{spec_id}` | write |
| `POST /pipeline-specs/{spec_id}/clone` | write |
| `GET /pipeline-specs/{spec_id}/comments` | read |
| `POST /pipeline-specs/{spec_id}/comments` | write |
| `POST /pipeline-specs/{spec_id}/execute` | write |
| `DELETE /pipeline-specs/{spec_id}/recommendation-dismissals` | write |
| `GET /pipeline-specs/{spec_id}/recommendation-dismissals` | read |
| `POST /pipeline-specs/{spec_id}/recommendation-dismissals` | write |
| `POST /pipeline-specs/{spec_id}/save-as-template` | write |
| `POST /pipeline-specs/{spec_id}/validate` | read |
| `DELETE /pipeline-templates/{template_id}` | write |
| `POST /pipeline-templates/{template_id}/create-pipeline` | write |
| `DELETE /pipelines/{pipeline_id}` | write |
| `GET /pipelines/{pipeline_id}` | read |
| `POST /pipelines/{pipeline_id}/deployments` | write |
| `GET /pipelines/{pipeline_id}/input-schema` | predict / read |
| `GET /pipelines/{pipeline_id}/versions` | read |
| `GET /projects/{project_id}/access` | read |
| `GET /projects/{project_id}/analyses` | read |
| `POST /projects/{project_id}/analyses` | write |
| `GET /projects/{project_id}/experiments` | read |
| `POST /projects/{project_id}/experiments` | write |
| `DELETE /projects/{project_id}/experiments/{experiment_id}` | write |
| `GET /projects/{project_id}/experiments/{experiment_id}` | read |
| `GET /projects/{project_id}/members` | read |
| `POST /projects/{project_id}/members` | write |
| `DELETE /projects/{project_id}/members/{user_id}` | write |
| `PATCH /projects/{project_id}/members/{user_id}` | write |
| `GET /projects/{project_id}/notebooks` | read |
| `POST /projects/{project_id}/notebooks` | write |
| `GET /projects/{project_id}/pipeline-specs` | read |
| `POST /projects/{project_id}/pipeline-specs` | write |
| `DELETE /registered-models/{model_id}` | write |
| `GET /registered-models/{model_id}` | read |
| `GET /registered-models/{model_id}/versions` | read |
| `POST /registered-models/{model_id}/versions/{version_id}/deployments` | write |
| `POST /registered-models/{model_id}/versions/{version_id}/promote` | write |
| `POST /registered-models/{model_id}/versions/{version_id}/request-promotion` | write |
| `POST /registered-models/{model_id}/versions/{version_id}/rollback` | write |
| `GET /runs/{run_id}` | read |
| `POST /runs/{run_id}/cancel` | write |
| `GET /runs/{run_id}/comments` | read |
| `POST /runs/{run_id}/comments` | write |
| `POST /runs/{run_id}/ensembles` | write |
| `GET /runs/{run_id}/ensembles/options` | read |
| `GET /runs/{run_id}/events` | read |
| `GET /runs/{run_id}/plots/{kind}` | read |
| `POST /runs/{run_id}/promote` | write |
| `GET /runs/{run_id}/trials` | read |
| `GET /runs/{run_id}/trials/{trial_id}` | read |
| `PATCH /runs/{run_id}/trials/{trial_id}` | write |
| `POST /runs/{run_id}/trials/{trial_id}/cancel` | write |
| `GET /runs/{run_id}/trials/{trial_id}/cohorts` | read |
| `GET /runs/{run_id}/trials/{trial_id}/cv` | read |
| `GET /runs/{run_id}/trials/{trial_id}/download` | read |
| `POST /runs/{run_id}/trials/{trial_id}/ensemble` | write |
| `GET /runs/{run_id}/trials/{trial_id}/export/{export_format}` | read |
| `GET /runs/{run_id}/trials/{trial_id}/plots/{kind}` | read |
| `POST /runs/{run_id}/trials/{trial_id}/predict` | write |
| `DELETE /runs/{run_id}/trials/{trial_id}/promote` | write |
| `POST /runs/{run_id}/trials/{trial_id}/promote` | write |
| `POST /runs/{run_id}/trials/{trial_id}/tune` | write |
| `POST /runs/{run_id}/wait` | read |
| `GET /sample-datasets` | read |
| `DELETE /schedules/{job_id}` | write |
| `GET /schedules/{job_id}` | read |
| `PATCH /schedules/{job_id}` | write |
| `POST /schedules/{job_id}/run-now` | write |
| `DELETE /sessions/{session_id}` | write |
| `GET /sessions/{session_id}/health` | read |
| `POST /sessions/{session_id}/heartbeat` | write |
| `DELETE /trials/{trial_id}` | write |
| `GET /trials/{trial_id}` | read |
| `PATCH /trials/{trial_id}` | write |
| `GET /trials/{trial_id}/explain` | read |
| `GET /use-case-templates` | read |
| `DELETE /webhooks/{webhook_id}` | write |
| `GET /webhooks/{webhook_id}` | read |
| `PATCH /webhooks/{webhook_id}` | write |
| `POST /webhooks/{webhook_id}/test` | write |
| `GET /workspaces` | read |
| `POST /workspaces` | write |
| `DELETE /workspaces/{workspace_id}` | write |
| `GET /workspaces/{workspace_id}` | read |
| `GET /workspaces/{workspace_id}/alert-rules` | read |
| `POST /workspaces/{workspace_id}/alert-rules` | write |
| `GET /workspaces/{workspace_id}/approvals` | read |
| `POST /workspaces/{workspace_id}/approvals` | write |
| `GET /workspaces/{workspace_id}/audit-logs` | read |
| `GET /workspaces/{workspace_id}/billing` | read |
| `POST /workspaces/{workspace_id}/billing/checkout` | session |
| `POST /workspaces/{workspace_id}/billing/portal` | session |
| `GET /workspaces/{workspace_id}/connections` | read |
| `POST /workspaces/{workspace_id}/connections` | write |
| `DELETE /workspaces/{workspace_id}/connections/{connection_id}` | write |
| `POST /workspaces/{workspace_id}/connections/{connection_id}/preview` | write |
| `GET /workspaces/{workspace_id}/connections/{connection_id}/tables` | read |
| `POST /workspaces/{workspace_id}/connections/{connection_id}/test` | write |
| `GET /workspaces/{workspace_id}/data-sources` | read |
| `POST /workspaces/{workspace_id}/data-sources` | write |
| `POST /workspaces/{workspace_id}/data-sources/from-connection` | write |
| `POST /workspaces/{workspace_id}/data-sources/from-sample` | write |
| `POST /workspaces/{workspace_id}/data-sources/upload` | write |
| `POST /workspaces/{workspace_id}/data-sources/upload-excel` | write |
| `POST /workspaces/{workspace_id}/data-sources/upload-parquet` | write |
| `GET /workspaces/{workspace_id}/deployments` | read |
| `GET /workspaces/{workspace_id}/drift-alerts` | read |
| `GET /workspaces/{workspace_id}/experiment-templates` | read |
| `POST /workspaces/{workspace_id}/experiment-templates` | write |
| `GET /workspaces/{workspace_id}/external-deployments` | read |
| `POST /workspaces/{workspace_id}/external-deployments` | write |
| `GET /workspaces/{workspace_id}/git-repositories` | read |
| `POST /workspaces/{workspace_id}/git-repositories` | write |
| `DELETE /workspaces/{workspace_id}/git-repositories/{repo_id}` | write |
| `PATCH /workspaces/{workspace_id}/git-repositories/{repo_id}` | write |
| `GET /workspaces/{workspace_id}/lineage` | read |
| `GET /workspaces/{workspace_id}/llm/consultations` | read |
| `DELETE /workspaces/{workspace_id}/llm/settings` | write |
| `GET /workspaces/{workspace_id}/llm/settings` | read |
| `PUT /workspaces/{workspace_id}/llm/settings` | write |
| `POST /workspaces/{workspace_id}/llm/test-connection` | write |
| `GET /workspaces/{workspace_id}/members` | read |
| `POST /workspaces/{workspace_id}/members` | write |
| `DELETE /workspaces/{workspace_id}/members/{user_id}` | write |
| `PATCH /workspaces/{workspace_id}/members/{user_id}` | write |
| `GET /workspaces/{workspace_id}/model-library` | read |
| `POST /workspaces/{workspace_id}/model-library/sync` | write |
| `PATCH /workspaces/{workspace_id}/model-library/{row_id}` | write |
| `GET /workspaces/{workspace_id}/onboarding` | read |
| `GET /workspaces/{workspace_id}/pipeline-templates` | read |
| `POST /workspaces/{workspace_id}/pipeline-templates` | write |
| `GET /workspaces/{workspace_id}/pipelines` | read |
| `GET /workspaces/{workspace_id}/projects` | read |
| `POST /workspaces/{workspace_id}/projects` | write |
| `DELETE /workspaces/{workspace_id}/projects/{project_id}` | write |
| `GET /workspaces/{workspace_id}/projects/{project_id}` | read |
| `POST /workspaces/{workspace_id}/quickstart/sample` | write |
| `GET /workspaces/{workspace_id}/registered-models` | read |
| `POST /workspaces/{workspace_id}/registered-models` | write |
| `GET /workspaces/{workspace_id}/schedules` | read |
| `POST /workspaces/{workspace_id}/schedules` | write |
| `GET /workspaces/{workspace_id}/secrets` | read |
| `POST /workspaces/{workspace_id}/secrets` | write |
| `DELETE /workspaces/{workspace_id}/secrets/{secret_id}` | write |
| `POST /workspaces/{workspace_id}/use-case-templates/{template_id}/use` | write |
| `GET /workspaces/{workspace_id}/webhooks` | read |
| `POST /workspaces/{workspace_id}/webhooks` | write |

## Commits

- `0eb7ea3d` feat(api): public REST API - route scopes, docs, rate-limit headers, idempotency
- `ab79acd0` docs(api): public API quickstart and release note

## Verification

- `test_public_api.py`: 485 passed (475 parametrised over 240 route/method pairs)
- `test_security_auth_sessions.py` + `test_session20.py`: 37 passed
- `test_account.py` + `test_security_audit_secrets.py`: 49 passed
- `test_security_deploy_authz.py` + `test_api.py`: 46 passed
- `test_ratelimit.py` + `test_batch_predictions.py`: 31 passed; `test_email_reset.py`: 31 passed
- ruff check + format: clean on every touched file

## Fix round 1

Commits: `dd2a7e95` (merge of `feat/studio-v2` @ c8884d1f, everify), `4c7041e6` (review fixes).

- **Everify merge.** The key-scope policy lives in `get_current_user_allow_unverified`; the
  everify `get_current_user` gate wraps it, so routes on either dependency enforce scopes, and
  `_enforce_key_scopes` is gone. Gate semantics are unchanged for sessions. API keys of
  unverified accounts get 403 `email_unverified` on **every** route, including the
  allow-unverified ones (`/auth/me`, verify, resend): a key never stands in for a verified
  email. That check runs before the scope check and the rate limit, so it wins and uses no
  budget. Mailer: everify's `_from_header`/brand were taken and the duplicate
  `smtp_from_name` setting dropped. Release notes keep both blocks.
- **Pending marker.** It lives `PYCARET_IDEMPOTENCY_PENDING_TTL_SECONDS` (120 s) and is
  extended after the batch upload is stored; the full 24 h TTL applies only on `complete`.
  A crashed request blocks retries for at most 120 s (tested with an injected clock).
- **Memory store.** Swept every 512 writes and capped at 50k rows (oldest evicted).
- **Redis.** No fallback: with Redis configured, any Redis error is a 503 `Retry-After: 5`,
  so a claim and its completion never land in different stores. Without Redis the store is
  per process (documented: run one API worker or use Redis).
- **Batch fingerprint.** Now file name + SHA-256 of the contents + options; the same name
  with other contents is 422.
- **Deleted replay target.** The key is reclaimed and a new resource created under it.
- **Superuser drop.** `drop_superuser_bypass` tracks the instance in a WeakSet and a
  SQLAlchemy `refresh` listener re-applies it, so `rollback`, `refresh` and `expire` keep it
  dropped; the flag is never persisted (tested).
- **`_key_workspace_mismatch`.** Reads `X-API-Key`, then `X-PyCaret-Key`.
- **`GET /auth/me/export`.** Now session-only.
- **Docs.** Error `detail` can also be `{code, message}` (everify's `email_unverified`):
  OpenAPI `Error` schema + `docs/api/README.md`.
- **New tests** (`test_public_api.py`): the route table covers both dependencies (asserts
  `/auth/me` is in it), unlisted-route fallback, batch idempotency (content hash, replay,
  reclaim), per-user isolation of the same key, an 8-thread race with exactly one winner
  (others 409), pending expiry, store cap, Redis 503, unverified keys refused, superuser drop
  across rollback/refresh/expire, and the bound-key check on both headers.

**SDK contract delta:** idempotency 503 means retry; 409 now carries `Retry-After: 2`;
`detail` may be an object; keys of unverified accounts get 403 `email_unverified`;
`/auth/me/export` refuses keys.
Round 1 verification: `test_public_api.py` + `test_email_verification.py` 525 passed; `test_security_auth_sessions.py` + `test_signup.py` 39 passed; ruff check + format clean on touched files.
