# Task saz: authorization fixes AZ-1 to AZ-5

Worktree `.worktrees/sv2-saz`, branch `feat/studio-v2-saz`, base `38ee22fa`. Nothing pushed or merged. No migration. `runs/orchestrator.py` untouched.

## Commits

- `a4695205` fix(api): SECURITY authorization fixes AZ-1..AZ-5 (backend, tests, release notes)
- `67e7f8fb` fix(web): hide actions a read-only or non-admin workspace role cannot take

## Findings fixed

### AZ-2 (High): deployments in `api-key` / `public` mode served every tenant

`api/deployments.py`, new `_authorise_prediction`, used by both `predict` and `predict_via_alias`:

- `workspace`, `api-key` and any unknown mode need workspace membership. A non-member now gets 404 instead of 403, so slugs cannot be probed.
- `api-key`: when the call was authenticated by `X-PyCaret-Key` (no bearer), a key bound to a workspace must be bound to the deployment's workspace (403 otherwise). An unbound personal key falls back to its owner's membership. Bearer sessions of members keep working, so the UI test panel is unchanged.
- `public`: only a workspace admin can create one (`_validated_auth_mode`, both create routes). Any signed-in user may call it (it still needs authentication, see open items). Calls from outside the workspace are:
  - rate limited per client IP and deployment (`rate_limit_public_predict_ip`, default 60 per `rate_limit_public_predict_window_seconds` 60, in `config.py`);
  - not written to `PredictionLog`, so they cannot be read back and do not feed drift;
  - answered `prediction failed`, without the exception text.
  Counters and metrics are still recorded.
- Alias route: from outside the workspace, every miss (unknown model, no production version, no deployment, non-public deployment) gets the same `404 model not found`. Members keep the detailed messages.

### AZ-1 (Medium): read-only workspace roles could write workspace resources

`require_workspace_writer(user, db, workspace_id)` in `api/project_access.py`. It is `_require_access` plus a 403 for `READ_ONLY_WORKSPACE_ROLES` (T27's set), and a drop-in replacement for `_require_access`. It is applied to:

- **Deployments:** delete pipeline, create deployment (both routes), delete, rollback.
- **Registry:** create, delete, status, request-promotion, rollback (`_model_write`).
- **Governance:** open, approve, reject, execute.
- **Data:** CSV/Excel/Parquet upload, register connector, delete, register sample.
- **Connections:** secrets and connections, create and delete.
- **Batch:** batch job create.
- **Monitoring:** alert rules create, patch and delete.
- **Templates:** pipeline templates create and delete.
- **External deployments:** create, delete, rotate-key and revoke-key.
- **Git repositories:** create, patch and delete.

Reads are unchanged.

### AZ-3 (Medium): queue admin routes were open to everyone

`api/queue_admin.py`: the router depends on `require_admin` (superuser). `/admin/system` masks the URL userinfo (`redis://***@host`) and reports a Redis failure by exception type only. Web: the command palette lists the audit and queues entries only for superusers. The sidebar already did.

### AZ-4 (Medium): direct promotion bypassed the approval workflow

- **Registry:** `/promote` with `status=production` or `set_current`, and registry `/rollback`, need a workspace admin (`is_workspace_admin`). Staging and archive moves stay open to writers.
- **Minimum approvals:** the floor is `Workspace.config["min_production_approvals"]` (default 1, `governance.min_production_approvals`). It applies to `request-promotion` and to `POST /workspaces/{ws}/approvals` for `promote_to_production`.
- **New cross-tenant bug, found and fixed:** `_dispatch_action` never checked that the target version belonged to the approval's workspace. A user could open an approval in their own workspace that targeted another tenant's version, sign it and execute it. Both `open_approval` and execute now go through `promotion_target`, which returns 404 when the version is in another workspace.

### AZ-5 (Medium): LLM review and drift analysis ignored project roles

`api/llm.py`: new `_readable_origin_run` calls `require_run_role(..., "viewer")` on the pipeline's origin run before the run's snapshot or leaderboard reaches the prompt. `review_deployment` and `analyze_drift` stamp `project_id`, `experiment_id` and `run_id` on the consultation, so the existing filters in `list_consultations` and `get_consultation` apply.

### Web (i18n en + es)

- **Shared hook:** `hooks/useWorkspaceAccess.ts`, with a pure `workspaceAccessFor` and a vitest. It fails open while the role is unknown and never grants admin while unknown.
- **Read-only roles:** writes are hidden or disabled on:
  - registry list and detail
  - deployment detail: delete, rollback, batch predict
  - approvals: sign, reject, execute
  - secrets and connections
  - data sources
  - alert rules
  - git repositories
  - external deployments: register, rotate, delete
  - template delete
  - the Deploy buttons on run and trial pages
- **Admin-only options:** registry rollback is shown only to admins, and the `public` auth option only to admins.
- **Copy:** the `authPublic` label now reads "any signed-in user". New key: `common:access.readOnlyWorkspace`.

## Tests

- **New test files:**
  - `services/api/tests/test_security_deploy_authz.py`: 13 tests (AZ-2, AZ-4). 12 failed on the base code; all 13 pass.
  - `services/api/tests/test_security_workspace_writes.py`: 9 tests. The AZ-1 sweep covers 37 write routes as `viewer` and as `service_account`; there are also AZ-3 and AZ-5 tests. 7 failed on the base code (the 2 that passed are writer/read controls); all 9 pass.
- **Regression pairs:** 22 existing API test files, run 2 at a time (`project_roles`, `external_deployments`, `batch_predictions`, `deploy_kits`, `drift_alerts_retraining`, `exports`, `phase9_finish`, `pipeline_management`, sessions 19/21/22/24/25/26/33, `connections_new_kinds_api`, `data_sources_uploads_api`, `upload_object_store`, `quickstart_sample`, `use_case_templates`, `llm`, `api`). All pass except 3, and those 3 also fail on base `38ee22fa`, so saz did not cause them:
  - `test_deploy_kits::test_kit_denied_to_non_members`: expects 403, T27 returns 404.
  - `test_session22::test_trials_persisted_for_compare_run`: a rank is `None`.
  - `test_session33::test_dispatcher_routes_use_gpu_to_gpu_queue`: 3 jobs instead of 2, because of the baseline trial.
- **Web:**
  - `npm run typecheck` and eslint (`--max-warnings 0`) are clean; `vite build` succeeds.
  - vitest: 763 tests. Under heavy machine load a different few tests timed out at 5 s in each full run; rerun alone, those files pass (56/56, including the new hook test).

## Open items

- **Merge overlap:**
  - **sdc:** `connections.py` and `data_sources.py` got one-line `require_workspace_writer` swaps; `git_repos.py` create and patch overlap DC-2.
  - **sau:** `config.py` has two new settings, placed away from the auth rate-limit block. AU-4 is the general API-key scope and workspace enforcement; saz checks the key binding only on predict.
  - **sll:** LL-3 (read-only roles calling the paid LLM routes `test-connection`, `analyze-dataset` and `design-experiment`) was left to sll; saz did not touch those routes.
- **`public` still needs authentication:** it means any signed-in user, not anonymous. Anonymous serving would need an optional-auth dependency in `auth/deps.py` (sau's file). The owner should decide.
- **Existing public deployments:** `public` deployments created by non-admins before this fix keep that mode. A data fix or a re-check on serve is the owner's call.
- **Left to members, read-only roles included:** `POST /deployments/{id}/metrics` (metric ingest, likely used by service accounts) and `POST /deployments/{id}/drift-reports`. They were not in the AZ-1 list.
- **No UI for the approvals floor:** `min_production_approvals` can only be set through `Workspace.config`; there is no UI or API to set it yet.
- **Web install:** `apps/web/node_modules` in sv2-saz is a junction to `studio-v2/apps/web/node_modules` (untracked, used for the checks).

## Fix round 1

Source: `task-saz-review.md`, verdict "Needs fixes" (AZ-4 self-approval).

### Commits

- `2c766851` fix(api): SECURITY AZ-4 no self-approval of production promotions
- `bc73517b` Merge feat/studio-v2 into feat/studio-v2-saz
- `502e3286` test(api): api-key test follows sau's fail-closed key binding

### AZ-4 self-approval (must-fix), per the coordinator's ruling

- **No auto-sign:** `request-promotion` (`api/registry.py`) never signs for the requester. Requests start `pending` with `approvals=[]`, and the comment goes into `request_payload`.
- **Who may sign a promotion:** `approve` (`api/governance.py`) accepts only a workspace admin or owner. The requester may not sign their own request, unless they are the workspace's sole admin (`_sole_admin`). That self-approval is always an explicit `approve` call.
- **When a promotion counts as approved:** `promotion_is_approved` ignores the requester's own signature, except in the sole-admin case. It also needs at least one admin signature, and the counted signatures must reach `max(required_approvals, min_production_approvals)`.
- **Execute:** `execute` re-checks `promotion_is_approved` and answers 409 otherwise. This also blocks rows approved under the old auto-sign rule.
- **Tests:**
  - an editor cannot self-approve (request is pending, execute gives 400, approve gives 403);
  - an admin cannot self-approve while another admin exists;
  - an admin approval lets the requester execute;
  - a sole owner can approve their own request explicitly (pending, then approve, then execute);
  - a legacy self-signed row is refused with 409.

### Recommended items, also done

- **Important 2:** calls from outside the workspace to a `public` deployment no longer touch `error_count`, `inference_count`, latency or metric rows.
- **Important 4:** `required_approvals` must be an integer of at least 1 (`requested_approvals`); anything else gives 400.
- **Minor 1:** authorisation runs before the status check, so a paused slug gives an outsider the same 404 as a missing one.
- **Minor 2:** the release note now documents the trusted-proxy and per-process behaviour of the rate limiter.
- **Minor 4:** the cross-workspace execute test is deterministic: it inserts the approval row directly and expects 404 at execute.
- **Web:** on promotion approvals, the Approve button is shown to admins only. The request-promotion copy is updated in en and es.

### Merge of feat/studio-v2

- **Backend:**
  - `connections.py` `create_connection` and `git_repos.py` create and patch now use `membership = require_workspace_writer(...)`, and keep sdc's DC-1/DC-2 docstrings and `check_secret_binding(..., membership)`.
  - `llm.py` keeps sll's `_require_llm_caller` and `postprocess=plain_text_advice`, plus saz's project, experiment and run stamping.
  - New: `POST /data-sources/{id}/refresh` now requires a workspace writer, because it writes a Dataset row.
- **Web:** `DeploymentVersionsCard`, `Connections`, `Secrets`, `Monitoring` and `RegisteredModelDetail` keep the a11y and visual-QA markup (`StatusChip`, danger-700 tokens) together with saz's role gating.
- **i18n and release notes:** the i18n files keep `skipToContent` and `access.readOnlyWorkspace`. The release notes keep both sides; the saz entries now sit at the end of the new `### Security` section.
- **Alembic:** a single head, `a3522c874369`.
- **sau interaction:** since AU-4, every workspace-bound API key fails closed with 403 at authentication. `test_api_key_mode_checks_the_keys_workspace` now expects that, and also checks that an unbound personal key works. saz's own key check in `deployments.py` stays as defence in depth.

### Tests after the merge (2 files at a time)

- **saz files:** `test_security_deploy_authz` passes (25/25) and `test_security_workspace_writes` passes.
- **Other files:**
  - `test_security_datasources` and `test_security_audit_secrets` pass.
  - `test_llm`, `test_llm_advisories`, `test_session19`, `test_session21`, `test_connections_new_kinds_api` and `test_data_sources_uploads_api` pass.
  - `test_security_auth_sessions` had one failure in a pair, `test_token_without_version_claim_matches_version_zero` (JWT signature). The same test passes when run alone, so it looks order-dependent.
- **Not from saz:** `test_project_roles::test_backfill_makes_only_editing_creators_owners` fails with "users has no column token_version". It is a T27 migration-backfill test broken by sau's `token_version` column. saz has no diff from feat/studio-v2 in `auth/`, `db/`, `migrations/` or these test files.
- **Web:** `npm run typecheck` is clean, and eslint is clean on the merged files.

### Still open, owner calls

- **Meaning of `public`:** anonymous serving, or signed-in users only (see the review).
- **Run promotion and the alias route:** registering a trial sets `current_version_id` on a staging version, so the alias route serves it (review Important 3, `runs.py`, outside saz).
- **No UI for the approvals floor:** `min_production_approvals` can still only be set through `Workspace.config`.
