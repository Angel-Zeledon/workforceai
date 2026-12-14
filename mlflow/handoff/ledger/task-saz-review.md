# Review: saz (authorization AZ-1 to AZ-5)

Worktree `sv2-saz`, branch `feat/studio-v2-saz`, base `38ee22fa`, commits `a4695205` and `67e7f8fb`. Read-only review. I ran both new test files: **22 passed** (183 s). I also ran a throwaway scan of every POST/PUT/PATCH/DELETE decorator in `api/*.py` (149 routes) and compared guards by hand.

## Assessment: Needs fixes

One must-fix: AZ-4 is not actually closed in the default configuration (self-approval, see Critical 1). Everything else is mergeable as is, and the rest of the package is solid. Merge conflicts with feat/studio-v2 are listed below; resolution is mechanical.

## Findings check

### 1. AZ-2 (High): pass, with two follow-ups

- `_authorise_prediction` (`api/deployments.py:665`) is used by both predict routes through `_execute_prediction` (`:721`).
  - `workspace`, `api-key` and unknown modes need membership. Non-members get 404, so slugs cannot be probed on that path.
  - `api-key`: `_key_workspace_mismatch` (`:649`) reads `X-PyCaret-Key` only when no `Authorization` header is present (a bearer JWT wins in `get_current_user`). A key bound to another workspace gets 403, even if its owner is a member of both. Personal unbound keys fall back to the owner's membership. Correct.
  - `public`: creation is admin-only (`_validated_auth_mode`, `:78`). Outsider calls are rate limited per IP and deployment, not written to `PredictionLog`, and get no exception text.
  - Alias route (`:841`): every miss looks the same to outsiders (404 "model not found"), and the check happens before any detail leaks.
- Tests cover all of this (`test_security_deploy_authz.py`: outsider, member, wrong-workspace key, unknown mode, no log, no error text, rate limit, alias).
- Not leaked: PredictionLog rows, error text, other tenants' model names. Still leaked or abusable: see Important 2 and Minor 1.

**Is "public deployments still require login" intended?** It is not a regression. On base `38ee22fa` the predict routes already took `user: CurrentUser`, so "public" never worked anonymously. It was a label lie ("Public (no auth)"). saz fixes the label to "any signed-in user" and gates creation to admins. That is safe, but it quietly drops the anonymous use case, and with open sign-up "any signed-in user" is nearly the same as "anyone who registers".

**Recommendation (owner call, not a blocker):** keep `public` and make it mean what the label said. It should be anonymous predict on that one deployment only, with:
- an admin-only opt-in, per deployment;
- an `OptionalUser` dependency applied only to `predict` and `predict_via_alias`; any other mode with no credentials gets 401;
- the existing per-IP limit plus a per-deployment global cap, and a cap on `rows` per call;
- no PredictionLog, no error text, and no counter or metric writes from anonymous calls (Important 2).

`OptionalUser` belongs in `auth/deps.py`, which sau edits, so do it after sau merges. Until then, current behaviour is the safe interim. If the owner does not want anonymous serving at all, remove `public` from `AUTH_MODES`, the UI option and the migration of existing rows. Do not leave the name `public` with signed-in semantics long term.

### 2. AZ-1: pass, no gaps on workspace-scoped resources

Every workspace-scoped write now goes through `require_workspace_writer` (`api/project_access.py:59`). Verified by decorator scan:

- Deployments (delete pipeline, create from pipeline or version, delete, rollback), registry (create, delete, status, request-promotion, rollback), and governance (open, approve, reject, execute through `_approval_access`, `governance.py:~148`).
- Data sources (uploads, connector, delete, sample), secrets, connections, batch, alert rules, pipeline templates (`_template(write=True)`), external deployments (`_get_for_user(write=True)`), git repos create/patch/delete.
- Schedules, webhooks, llm settings, model-library: already `_require_admin`, so viewers and service accounts are out.
- SQL-running routes (`connections.py` preview/test/from-connection/refresh): `_require_sql_role` already denies read-only roles.
- Quickstart sample and use-case templates: have their own read-only checks.
- `git_repositories/{id}/publish` and templates `save-as-template`: project `editor` check, which caps read-only workspace roles.
- Remaining member-level writes (not read-only-gated, all flagged by the report or low risk): `POST /deployments/{id}/metrics` (`monitoring.py:213`), `POST /deployments/{id}/drift-reports` (`drift.py:122`), `drift-alerts/{id}/acknowledge` (already blocks viewers). Ingest by service accounts is plausibly intended; see Minor 3.
- The sweep test covers 37 routes for both `viewer` and `service_account`.

### 3. AZ-3: pass

`api/queue_admin.py:~33`: router-level `Depends(require_admin)`, which is superuser only (workspace admins are excluded, which is right for installation-wide data). The Redis URL userinfo is masked (`_mask_url`) and the Redis error is reported by type only. Parametrized tests cover `/queues`, `/workers` and `/system`.

### 4. AZ-4: partial. Direct paths are closed, the approval path is not a real gate by default

- Closed: `set_version_status` (`registry.py:~260`) needs a workspace admin for `production` or `set_current`. Registry `/rollback` (`:381`) is admin only. `_require_direct_promoter` is applied. Floor `min_production_approvals` is applied to `request-promotion` (`:321`) and to `POST /approvals` (`governance.py:129`).
- Not closed: see Critical 1.
- Related, outside saz scope: Important 3 (promote-from-run).

### 5. AZ-5: pass

`_readable_origin_run` (`api/llm.py:518`) runs `require_run_role(..., "viewer")` before the prompt is built in both `review_deployment` and `analyze_drift`, and the consultation is stamped with project, experiment and run id, so the `list_consultations` and `get_consultation` filters now apply. Test: `test_review_and_drift_need_the_run_project`. A pipeline with no origin run, or a deleted one, falls back to workspace-level data. OK.

### 6. Extra fix (cross-workspace promotion): pass, test is weaker than it looks

`promotion_target` (`governance.py:60`) is used both at `open_approval` and in `_dispatch_action`, so a version in another tenant returns 404 on open and on execute. Covered by `test_approval_cannot_promote_another_workspaces_version` (`test_security_deploy_authz.py:345`). Weakness: because open now refuses, the `if r.status_code == 201:` branch is dead, and the execute-time guard (the defense in depth) is never exercised. See Minor 4.

### 7. The 3 "also fail on base" tests: all three are known-stale and already fixed on feat/studio-v2

| Test | Why it fails | Fix on feat/studio-v2 |
|---|---|---|
| `test_deploy_kits::test_kit_denied_to_non_members` | T27 project roles return 404 for non-members, test expects 403 | `6d11e6fc` test(api): deploy-kit non-member check expects 404, not 403 |
| `test_session22::test_trials_persisted_for_compare_run` | The automatic baseline trial has `rank=None`; the test sorts all ranks (TypeError) | `81c426ec` trials-ranking test accounts for the baseline trial (V2) |
| `test_session33_gpu_distributed::test_dispatcher_routes_use_gpu_to_gpu_queue` | Baseline `dummy` trial adds a third Job (3 != 2) | `fdee0ac9` GPU dispatch test expects the automatic baseline trial (V4) |

None of the three commits is an ancestor of `38ee22fa`; all three are ancestors of `feat/studio-v2`. `git diff HEAD feat/studio-v2` shows only those test files differing. saz did not cause them and does not need to fix them. They will go green on merge.

### 8. Merge overlap

See the Merge overlap section.

## Issues

### Critical

1. **AZ-4 still bypassable by any editor in a default workspace (self-approval).**
   - `registry.py:321-342`: the requester is auto-signed as approval 1. With the default floor of 1 (`governance.py:51`), the workflow is created already `approved`.
   - `governance.py:221`: `execute` only needs `require_workspace_writer`, and `_dispatch_action` (`:~254`) does not check the executor's role or that the signer is not the requester.
   - Result: editor calls `request-promotion` then `execute`, and the version is in production. This is the exact bypass AZ-4 describes, in two calls instead of one. The same applies to `approve` (`:157`): any writer can sign, including the requester via `POST /approvals`.
   - Must fix, either of:
     - (a) require a workspace admin to `execute` a `promote_to_production` approval, and an admin signature among the approvals; or
     - (b) the requester's signature does not count toward the floor, and the floor defaults to at least 2 for production.
     - Option (a) is simpler and also fits the UI (Approvals page already shows admin buttons).
   - Add a test: an editor cannot reach `production` in the default config.

### Important

2. **Outsider calls to a `public` deployment still write counters and metrics** (`deployments.py:746`, `:762`, `:777`, `:798`): `error_count`, `inference_count`, p50/p95, and `record_predict_metrics` run for non-members. A stranger can inflate the owner's error rate or latency and trip alert rules (the audit's "poisons performance" harm, only half fixed; drift via PredictionLog is fixed). Skip the counter and metric writes when `log_call` is false.
3. **Registering a trial promotes it into the alias** (pre-existing, `api/runs.py:1010`): `rm.current_version_id = rmv.id` is set for a `staging` version. The alias route (`deployments.py:~891`) treats `current_version_id` as production. A run `editor` can register, deploy and then serve through `/inference/{ws}/{name}/predict` with no approval and no admin. Not in saz scope, but it sidesteps AZ-4's intent. Log as a follow-up (set `current_version_id` only on production, or require `status == "production"` in the alias lookup).
4. **Default floor of 1 plus requester-chosen `required_approvals`** (`registry.py:322` `int(...)`, `governance.py:128` `int(...)`): a non-numeric value raises an unhandled ValueError (500). Coerce and validate (`>= 1`, integer).

### Minor

1. `deployments.py:717`: the `status != "active"` check runs before authorisation, so an outsider can distinguish a paused or non-active slug (409) from a missing one (404) in any mode. Authorise first (or return 404 for outsiders).
2. Public-mode rate limit is per IP; behind a proxy it depends on `trust_forwarded_for` and `forwarded_for_hops` (`ratelimit.py:200`). Document that in the release note. The limiter is in-memory unless `runs_backend=redis` (`ratelimit.py:171`), so with several API workers the cap multiplies.
3. `POST /deployments/{id}/metrics` (`monitoring.py:213`) and `POST /deployments/{id}/drift-reports` (`drift.py:122`) accept read-only roles (known, reported). If service accounts must ingest, leave it and say so in the audit ledger.
4. `test_security_deploy_authz.py:345-368`: make the cross-workspace test deterministic by inserting an `ApprovalWorkflow` row directly in the outsider's workspace with the foreign `target_id`, then asserting that `execute` returns 404. Drop the `if r.status_code == 201` branch.
5. No test for `public` + non-active deployment, or for an unbound personal API key on an `api-key` deployment.
6. Existing `public` deployments created by non-admins before the fix stay public (reported). Add a serve-time check or a one-off data fix.
7. `min_production_approvals` has no API or UI to set it (reported). Required to make Critical 1 option (b) useful.

## Merge overlap

Merge test: `git merge-tree` of saz HEAD against `feat/studio-v2` (tip `ba42f86d`, which already holds sdc, sll, sfl, snet) and against `feat/studio-v2-sau`. Nothing was modified.

**Against feat/studio-v2 (sdc, sll in there): 11 conflicting files, 3 backend**

- `api/connections.py`: one hunk, `create_connection` (~line 433 of the merged file). Resolve to `membership = require_workspace_writer(user, db, workspace_id)` and keep sdc's longer docstring (DC-1/DC-2) and everything after it that uses `membership`. The other four saz swaps (`create_secret`, `delete_secret`, `delete_connection`, import) auto-merge. Keep `from ...project_access import require_workspace_writer`.
- `api/git_repos.py`: three hunks, all sdc DC-2.
  - Imports: keep both `check_secret_binding` and `require_workspace_writer`.
  - `create_repo`, `patch_repo`: use `membership = require_workspace_writer(...)` and keep sdc's `check_secret_binding(..., membership)`.
  - `delete_repo` (sdc left `_require_access`) auto-merges to saz's writer.
  - `publish_repo` is untouched by saz.
- `api/llm.py`: two hunks, `review_deployment` and `analyze_drift`. Keep saz's `project_id`, `experiment_id`, `run_id` lines and add sll's `postprocess=plain_text_advice`. sll's `_require_llm_caller(request, ...)` replaces `_require_access` on these routes; saz's `_readable_origin_run` is called after it. Note sll's side keeps `run_id=pipeline.origin_run_id`; take saz's (`origin_run.id if origin_run else None`).
- `api/data_sources.py`: auto-merges. All write routes end up on `require_workspace_writer`; sdc's `_require_sql_role` paths stay. Re-check with the sweep test after merge.
- `config.py`: auto-merges (saz adds `rate_limit_public_predict_*` near `enable_deployments`).
- `docs/revamp/release_notes_pycaret4.md`: text conflict, keep both entries.
- Web, content conflicts (all i18n or role-gating hunks next to sdc/xa-xe a11y changes): `components/DeploymentVersionsCard.tsx`, `i18n/locales/en/common.json`, `i18n/locales/es/common.json`, `pages/Connections.tsx`, `pages/Monitoring.tsx`, `pages/RegisteredModelDetail.tsx`, `pages/Secrets.tsx`. Keep both sets of changes; the hook `useWorkspaceAccess` is new and saz-only.
- After merge: re-run `test_security_deploy_authz.py`, `test_security_workspace_writes.py` and sll's `test_security_llm*` tests.

**Against feat/studio-v2-sau (in progress): only 2 shared files**

- `config.py`: both add settings in different places; textual merge is clean (sau's auth rate-limit block is far from saz's block).
- `docs/revamp/release_notes_pycaret4.md`: text conflict, keep both.
- Semantic overlap: sau AU-4 (API-key scope and workspace binding in `auth/deps.py`) and saz `_key_workspace_mismatch` (`deployments.py:649`) both read `ApiKey.workspace_id`. They do not conflict, but if AU-4 enforces the binding in `get_current_user`, saz's check becomes redundant, not wrong. Keep saz's for deployment serving until sau lands; then re-run the `api-key` test.
- The recommended anonymous `public` mode needs `auth/deps.py` (sau) so it should land after sau.

**Against sfl/snet:** no file overlap with saz.

## Must-fix list

1. Close AZ-4 self-approval (Critical 1): production promotion needs an admin to execute or sign, or the requester's signature cannot satisfy the floor; add a test that an editor cannot reach `production` by default.

Recommended in the same round (small): Important 2 (skip counters and metrics for outsider public calls), Important 4 (validate `required_approvals`), Minor 4 (deterministic cross-workspace execute test). Owner decision, not blocking: the meaning of `public` (anonymous vs signed-in).
