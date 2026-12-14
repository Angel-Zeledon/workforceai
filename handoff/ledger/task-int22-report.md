# task-int22 report (INT22 integrator)

Branch `feat/studio-v2-int22`, worktree `.worktrees/sv2-int22`, base `113f1df37` (int21 with every campaign-c1 fix). Nothing pushed, main untouched, docs/revamp untouched, no pytest/vitest launched (campaign c3 runs on this HEAD).

## Merges (one `--no-ff` merge commit each, in order)

| # | Branch | Ref merged | Merge commit |
|---|---|---|---|
| 1 | feat/studio-v2-platform | 51dda50a0 | f1479682d |
| 2 | feat/studio-v2-k8sexec | 5d3b6f0c3 | (INT22: merge feat/studio-v2-k8sexec) |
| 3 | feat/studio-v2-devx | ed721988b | |
| 4 | feat/studio-v2-trackcompat | 2094dd8b9 | |
| 5 | feat/studio-v2-dlauto | d0deb2b68 | |
| 6 | feat/studio-v2-featstore2 | 5a7e7f831 | |
| 7 | feat/studio-v2-ragops | 14539df54 | |
| 8 | feat/studio-v2-govern2 | e1778bc1e | |
| 9 | feat/studio-v2-sitecontent | 66fb34193 | 95643d906 (clean) |
| 10 | feat/studio-v2-enterprise | 5cda8dc68 | |
| 11 | feat/ent-contract | e37fe5bda | |
| 12-15 | feat/ent-errors / -dryrun / -estimate / -rundiff | 4c8cecb12 / c3537ebe3 / 959773719 / e65bcb149 | clean merges |
| 16 | feat/studio-v2-llmbase | b7ce53974 | 00bfe3464 |
| 17 | feat/studio-v2-leaderlock | 5d11f9064 | 328b47ad3 |

Then: `62d14cc9e` (Docker test rig committed, `logs/` git-ignored), `ac1c737b1` (seams), and the report commit. `git log --oneline --merges 113f1df37..HEAD` lists every merge.
Not merged (as instructed): deploytargets, agentcore, bi-semantic, bi-rls, analyst-*, byomodel, helptips.

## Conflicts and resolutions

- **i18n JSON** (every branch): a 3-way key merge (base/ours/theirs, union of keys, a side's change wins over the base). The only real value conflict was `errors.codes.forbidden` (dlauto vs int21); int21's broader text was kept.
- **tests/_error_codes.py**: superset each time (training/genai/scale + MFA/WebAuthn + ragops + contract codes).
- **platform** (based on int20, 268 commits behind):
  - `auth/deps.py`: labeling's `annotator_policy.enforce` vs `authz.prepare_request`. The annotator wall now runs *inside* `authz.prepare_request`, and `deps.py` only calls authz.
  - `api/workspaces._require_access` keeps the annotator check and adds `authz.enforce_membership`.
  - `labeling/service.access` now calls `authz.enforce_membership` (custom roles and the 2FA policy apply to labeling).
  - `members.py`: the wsowner owner-demotion guard is kept and uses `new_role` (custom roles resolve to their base).
  - `registry.py`: `authz.require(model.production)` plus the validator gate.
  - `tokens.py`: the `am` claim with `get_settings()`.
  - `serving.py`: `_loads` (joblib fallback) plus the LRU cap.
  - `app.py`: the pipedag heartbeat/sweep and platform's reconcile job, plus the identity router block.
- **Helm**: the `api-deployment` env is kept from both sides (serving-runtime env plus `extraEnv`; minio/S3 moved into `pycaret.serverEnv`). The GPU blocks were unified; see Seams.
- **k8sexec**: unions of usage items and caps (billing, config, UsagePlan, types). The `sample` and `compute_pool_id` fields both live on the run request.
- **devx**: the agent finish body keeps both `reason` and `image`. Notebook server start keeps both `pool_id` and `ssh_public_keys`, and the audit payload carries both.
- **dlauto**: WorkspaceSettings has the metrics plus model-breadth panel and the costs tab. Dispatch snapshot keys come from both sides.
- **ragops / govern2**: app router blocks, SDK exports, MCP tool scopes/lists/tests and web pages all unioned. These are the deployment cost card plus comments, and push-to-hub plus the governance cards.
- **enterprise**: `serving._load` verifies the signature first, then unpickles through `_loads`.
- **llmbase**: almost everything was already present. Its two ragops web fixes were kept, and **its empty Alembic merge migration `c5e7a9b1d3f2` was dropped**, because the chain is linear.
- **leaderlock**: `scheduler.py` resolved as described in Seams.

## Alembic

There are 104 revisions, with one root `9f9b7c770df0` and **one head, `b3d5f7a9c1e2`**. There are no merge revisions and no duplicate ids. Platform had already renamed `a7c3e9b1d5f2` to `3ee22fe321d9`.

Chain added on top of int21's head `f7d2b4a6c8e1` (`down_revision` edited; ids unchanged):

```
f7d2b4a6c8e1 (repro, int21 head)
 -> 3ee22fe321d9 platform_auth      (was f1a3c5e7b9d2)
 -> k3c5e7a9b1d4 managed_compute    (was n1b3d5f7a9c2)
 -> c4e8a1d6b3f7 devx               (was n1b3d5f7a9c2)
 -> 5dded72bcf6d trackcompat        (was n1b3d5f7a9c2)
 -> d4a7c2e9b1f6 dlauto             (was n1b3d5f7a9c2)
 -> c9e4a7b2d6f1 featstore2         (was n1b3d5f7a9c2)
 -> 9c4e1a7b2d65 ragops             (was n1b3d5f7a9c2)
 -> e7a1c3b5d9f4 govern2            (was n1b3d5f7a9c2)
 -> a8c2e4f6b1d3 prediction_trace   (was f7d2b4a6c8e1)
 -> b3d5f7a9c1e2 scheduler_lease_epoch (leaderlock, unchanged)
```

Prod head `e8b2d4f6a1c3` is an ancestor on the single chain. **Upgrade/downgrade from it has NOT been run** (c3 must run it on Postgres). In particular, check `3ee22fe321d9`, which batch-alters `workspace_members` and `sessions` after 20 newer revisions.

## Seams wired

- **Helm GPU: one value, `gpu`.**
  - `gpu.worker` is platform's pool for the `gpu` queue. That queue is real: AutoML `use_gpu` and GPU ensembles use it.
  - `gpu.agents` is dltrain's CUDA compute agents.
  - `gpu.nodeSelector`, `tolerations`, `affinity` and `runtimeClassName` are shared by both.
  - Also updated: the templates, `_helpers.tpl`, `values.yaml`, the three Terraform `helm.tf` files (`gpu = { nodeSelector, tolerations, worker = { enabled = true } }`), `test_helm_chart.py` (a new test checks that the old keys are gone), the README and the `self-hosting/kubernetes` docs in en and es (es re-stamped).
- **Scheduler leader: one mechanism**, leaderlock's `pycaret_server.leader`: a Redis `SET NX` lease, else a DB lease with epoch fencing.
  - pipedag's `scheduler_lock` is a facade over it, and `_LeaderGatedScheduler` gates every APScheduler job. The k8s scaler is gated too.
  - Platform's `PYCARET_SCHEDULER_ENABLED` is kept, because it pauses the scheduler in API pods behind the Helm scheduler Deployment. It is not a leader mechanism.
  - Platform's `system:scheduled-jobs-reconcile` is replica-local, so every replica's copy stays current.
- **Artifact integrity:**
  - `put_file` now signs serialized keys as well (streamed SHA-256, local and S3). Before this, only `put_bytes` did.
  - New `integrity.read_verified()` is used by `scale/batch.py` (backend batch scoring) and `scale/agent_tasks.model_blob`, so bytes are verified before they leave the server. Remote Dask/Ray/agent workers do not hold the secret.
  - `agents/package_loader.py` only loads what `package_exec.fetch_package` verified against the server-recorded SHA-256, and that checksum is now mandatory.
  - trackcompat's MLmodel importer and package-from-run create `ModelPackage` rows with a SHA-256, so they are covered the same way.
- **repro idle-stop vs devx SSH keep-alive**: verified, no change needed. Every idle stopper (the reaper, `stop_idle_notebooks` and the costs server stopper registered in `seams.py`) works from `last_activity_at`, and SSH activity only touches through `servers.touch_ssh`, which applies the cap.
- **devx registry 30-day protection**: the `_digests_in_recent_runs` check also keeps digests referenced by tracking-run tags (`mymlflow.image_digest` / `mymlflow.image_registry`) on runs created in the window. If the lookup fails, nothing is offered for deletion.
- **trackcompat imported models are signed**: see artifact integrity above.
- **PlanLimitsRead**: 92 caps in config, `PlanLimitsRead` and web `PlanLimits` (statically compared, all equal).
  - Fixed along the way: featstore2's usage items `feature_stream_ingests`, `feature_transforms` and `quarantined_rows` were missing from the `UsageItem` literal, so `/billing/usage` would have raised a pydantic error.
- **Central RBAC**: `TAG_RULES` for every tag of the merged branches, at build/operate tiers so no editor loses access. Costs and audit streams are `settings.manage`; their handlers were already admin-only.
  - New `OVERRIDES` for scoring and read-style POSTs:
    - online features, runtime predict and predict-async: `model.predict`
    - training-set and transform previews and SQL, RAG query, tool-check and `runs/estimate`: `workspace.read`
    - RAG ask and guardrail test: `llm.use`
    - trace feedback: `comment.write`
  - Labeling routes through central RBAC (see Conflicts).
- **OpenAPI**: the duplicated `integrations` tag is now one entry. All merged branches register their tags; see the Docker probe below.
- **Not wired**:
  - k8sexec's `PoolExecutionBackend` is not registered as the scale backend `kubernetes`, because it needs a `scale_task` agent kind.
  - Cost budgets do not block pool launches.
  - `computeExecutor` keys are not added to `values.yaml`.
  - Terraform spot/GPU node pools do not match the k8sexec presets.
  - The OIDC vs SAML/SCIM plan gate is inconsistent.
  - devx SSH has no Kubernetes runtime bridge.

## Checks run

Host static checks after every merge:
- `ast.parse` of the changed .py files
- `json.load` of the changed JSON files
- no conflict markers
- a duplicate-definition scan: the only hit is the pre-existing `_items` defined twice in the SDK `resources.py`
- a static Alembic graph: one head, no duplicates, no missing parents, no merges

Docker results: see "Docker results" at the end.

## New env vars (PYCARET_ unless noted; all optional)

- **platform**: `MFA_REQUIRED`, `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGINS`, `SAML_CLOCK_SKEW_SECONDS`, `RATE_LIMIT_SCIM_PER_MINUTE`, `SCHEDULER_ENABLED`, `SERVING_CACHE_MAX_MODELS`, `SHARED_CACHE_TTL_SECONDS`, `REQUIRE_EXTERNAL_SECRETS` (entrypoint).
- **k8sexec**:
  - `K8S_ALLOW_IN_CLUSTER`, `K8S_FAKE`, `K8S_AGENT_IMAGE`, `K8S_AGENT_URL`, `K8S_SCALER_INTERVAL_SECONDS`, `K8S_NODE_START_TIMEOUT_SECONDS`, `K8S_MAX_PREEMPTIONS`, `K8S_CHECKPOINT_MAX_BYTES`, `K8S_CHECKPOINT_INTERVAL_SECONDS`, `K8S_NOTEBOOK_STORAGE_GI`
  - `TRIAL_CPU_LIMIT`, `TRIAL_MEMORY_GB`, `TRIAL_SLOT_WAIT_SECONDS`
  - Agent: `MLFLOW_AGENT_IDLE_EXIT_SECONDS`, `MLFLOW_AGENT_POOL_NODE`
- **devx**:
  - Server: `NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS`, `TRAINING_REGISTRY_KEEP_DIGESTS`, `TRAINING_REGISTRY_PROTECT_DAYS`
  - Agent: `MLFLOW_AGENT_PUSH_IMAGES`, `MLFLOW_AGENT_BUILD_IMAGES`, `MLFLOW_AGENT_BASE_IMAGE`, `MLFLOW_AGENT_CONDA_BASE_IMAGE`, `MLFLOW_AGENT_GPU_BASE_IMAGE`, `MLFLOW_AGENT_BUILD_TIMEOUT`
  - Container: `MLFLOW_SSH_AUTHORIZED_KEYS_B64`
- **trackcompat**: `TRACKING_MAX_DASHBOARDS_PER_PROJECT`, `TRACKING_MAX_DASHBOARD_PANELS`, `TRACKING_MAX_ALERT_RULES_PER_WORKSPACE`, `TRACKING_MAX_TABLE_PREVIEW_ROWS`, `TRACKING_MAX_TABLE_PREVIEW_BYTES`.
- **dlauto**: `NEURAL_GPU`.
- **featstore2**: `FEATURE_REDIS_URL`, `FEATURE_CACHE_SECONDS`, `FEATURE_CACHE_MAX_ENTRIES`, `FEATURE_TRANSFORM_MAX_ROWS`.
- **ragops**: `RAGOPS_ENABLED`, `RAGOPS_INDEX_BACKEND`, `RAGOPS_MAX_PIPELINES`, `RAGOPS_MAX_DOCUMENTS_PIPELINE`, `RAGOPS_MAX_CHUNKS_PIPELINE`, `RAGOPS_MAX_EVAL_ITEMS`, `RAGOPS_MAX_SIM_TURNS`, `RAGOPS_MAX_SIM_SCENARIOS`, `RAGOPS_MAX_JUDGE_SESSIONS`, `RAGOPS_HASHING_DIM`, `RAGOPS_GUARDRAIL_EVENT_DAYS`, `RAGOPS_GUARDRAIL_JUDGE_TIMEOUT_SECONDS`.
- **govern2**: `TRANSFER_MAX_BYTES`, `GITHUB_API_URL`, `AUDIT_SINK_INTERVAL_SECONDS`, `AUDIT_SINK_BATCH`, `AUDIT_SINK_LAG_SECONDS`.
- **enterprise**: `ARTIFACT_REQUIRE_SIGNATURE` (default off). Rotating `JWT_SECRET` invalidates every artifact signature.
- **leaderlock**: `LEADER_REDIS_URL`, `SCHEDULER_LEASE_RENEW_SECONDS`.
- **New evaluation caps** (PlanLimits):
  - k8sexec: `max_compute_clusters` 1, `max_compute_pools` 2, `max_pool_nodes` 2, `max_pool_gpus` 1
  - featstore2: `max_feature_stream_ingests`, `max_feature_transforms`, `max_quarantined_rows`
  - govern2: `max_audit_sinks`, `max_catalog_connections`, `max_model_transfers_per_day`

## Deps

No manifest or lock changed, so nothing was regenerated. The list is in `deps-int21.md` § INT22:
- Image-only: openssh-server (BSD) and code-server (MIT); the miniforge base is BSD-3.
- Terraform providers are MPL-2.0 operator tooling (already accepted).
- The official mlflow client exists only in the throwaway conformance image.

## Known gaps per branch (nothing below has been run)

- **platform**: round 2 was cut by the usage limit. Passkey sign-in, SAML SLO/signed requests and the GKE/AKS Terraform modules are committed but not in its report. Helm and Terraform have never been validated with their own tools. The `test_security_datasources.py` role change may be needed.
- **k8sexec**: no live cluster; no preemption by priority; the scale `kubernetes` backend is not wired; `computeExecutor` is not in `values.yaml`.
- **devx**: one registry per workspace with basic auth; no SSH on the Kubernetes or dev runtimes.
- **trackcompat**: the conformance harness has never run against the 2.x/3.x clients; trace and prompt compat routes are missing.
- **dlauto**: BYO estimators are agent-only; the torchvision weights terms are unverified.
- **featstore2 / ragops / govern2**: no task report on featstore2; ragops and govern2 tests are written but not run.
- **sitecontent**: site and learn builds were never run; the capabilities text now matches merged branches, but its links are unchecked.
- **enterprise / ent-***:
  - The ent-errors, dryrun, estimate and rundiff tests have not run.
  - Many other unpickle sites (`runs.py`, `plots.py`, `fairness*.py`, `orchestrator.py`, `ensembles.py`, `exports`) still use `joblib`/`cloudpickle` on store bytes without `read_verified`. That is outside this brief's list and is a follow-up.
- **leaderlock**: there is no real-Redis test; agent and serving supervisors were not reviewed.
- **RBAC**: new tag classifications were chosen by tier from handler checks and are not behaviour-tested. Watch c3 for unexpected 403s on read-style POSTs.

## Base fixes after the merges (coordinator requests and test runs)

- `55eda3498`: the `workspace-ownership` tag is classified (`workspace.read`; the handlers enforce owner/recipient checks).
- `837c916c6`: `scale_dataset_too_large_for_memory` gets its en+es strings. A normal predict omits `dry_run`, where it used to return `null`.
- `8d6a31d64`, ESLint and i18n:
  - removed the unknown rule `jsx-a11y/media-has-caption` from `ArtifactBrowser`;
  - removed the duplicate `annotator` key in `WorkspaceMembers`;
  - renamed `ragops_eval_too_many` to `ragops_eval_limit_exceeded`, because i18next reads a `_many` suffix as a plural form;
  - replaced the `boards` hint placeholders.
- `bcb006d08`: annotators may read `GET /workspaces/{id}` and `/my-permissions`. A write they are refused answers `annotator_access_only`, as `test_labeling` requires.
- `414f9bfe2`: **real bug** fixed. The authz route-permission cache was keyed by `id(route)`, and ids get reused after garbage collection, which gave results that depended on test order. It is now keyed by `(method, template, tags)`.
- `c9f18e19f`: evidence routes are classified `workspace.read` (membership). The evidence handlers' `EVIDENCE_ROLES` (admin roles plus `validator`, 403 `evidence_role_required`) stay the gate, which `test_evidence` requires. `computeExecutor` is now declared in Helm `values.yaml`.
- `d37775d7d` and `df18a43e6`: govern2 and feature-platform tests that had never run on their branches. Fixed fixtures (`created_by`, no `name` on Deployment), keyword-only calls, the rule shape, the UC mock catalog and the sink body style, and the migration test now walks the chain.
- `9c1e1f576`: tsc fixes (ModelBreadthPanel Button size, govern2 catalog config type). For ESLint, `--max-warnings 0` now passes: 34 `react-refresh/only-export-components` per-line disables, the same practice the codebase already uses.
- `64b820f39`: web vitest fixes.
  - The `/dashboards` routes are registered.
  - Tests that had never run now use `selectOptions` for native selects and match labels by prefix or selector.
  - Page tests mock the govern2 cards, comments and column lineage.
  - The RegistryPanel placeholder is localised.

## Checks run and results (all in Docker via handoff/testrig)

| Label | HEAD | What | Result |
|---|---|---|---|
| int22-static2 | b6b572834 | `py_compile -W error` on 265 changed .py; `alembic heads` | OK; single head `b3d5f7a9c1e2` |
| int22-probe2 | b6b572834 | `create_app()` route walk plus OpenAPI tags | 1387 routes; 10 on the fallback (`workspace-ownership`, then fixed); no undocumented tags |
| int22-py4 | d37775d7d | pytest: authz_routes, evidence, helm_chart, error_codes, labeling, predict_dry_run, int21c_seams, govern2, feature_platform | 246 passed, 3 failed (fixed in `df18a43e6`) |
| int22-py5 | df18a43e6 | pytest: govern2, feature_platform | **62 passed, 0 failed** |
| int22-alembic1 | 64b820f39 | SQLite: `upgrade head`, `downgrade e8b2d4f6a1c3` (prod head), `upgrade head` | **OK** (current `e8b2d4f6a1c3`, then `b3d5f7a9c1e2`) |
| int22-ci3 | 64b820f39 | web `tsc -b`, `eslint --max-warnings 0`, full vitest | **tsc 0 errors, eslint clean**; vitest 3224 passed, **1 failed** |

Remaining known failure:
- `EnvironmentBuilds.test.tsx > shows the error when the list cannot be read`. It fails in about 15 ms, with the rejection `Error: boom` surfacing as the test's error, even when the test runs alone. Building the rejection inside the call did not help. The component code looks right (`useQuery` plus `errorMessage`), so the cause is not found.

Not run (left to campaign c3):
- the full API, engine, MCP and SDK suites;
- Alembic upgrade/downgrade on **Postgres**;
- `apps/site` and `apps/learn` builds.

Commands (from the main checkout):

```
H=handoff/testrig; WT=$PWD/.worktrees/sv2-int22
PRIO=1 $H/run-node.sh $WT int22-ci4 apps/web 'npm run typecheck && npm run lint && npx vitest run --poolOptions.forks.minForks=1 --poolOptions.forks.maxForks=3'
PRIO=1 $H/run-py.sh $WT int22-api "services/api/tests -q --timeout=400"
$H/run-sh.sh $WT int22-alembic-pg mymlflow-test 'cd services/api && PYCARET_DATABASE_URL=postgresql+psycopg://test:test@pg:5432/test uv run alembic upgrade head && uv run alembic downgrade e8b2d4f6a1c3 && uv run alembic upgrade head'
```

## Final state

All work is committed on `feat/studio-v2-int22` and nothing was pushed. Alembic has one head, `b3d5f7a9c1e2`. tsc and eslint are clean.

---

# INT22b (2026-12-13/14, same branch `feat/studio-v2-int22`, from c825a5f1e)

One `--no-ff` merge commit per branch ("INT22b: merge <branch>"), integration fixes as separate commits. Nothing pushed; docs/revamp untouched. `git log --oneline --merges c825a5f1e..HEAD --first-parent` lists the merges.

## Merged (order)
nav-personas, entity-graph, inbox-activity, helptips, api-only-ui, de-transforms, byomodel, bi-rls, bi-semantic, analyst-dash, **analyst-sql** (controller: right after dash), analyst-pivot, analyst-reports, agentcore, agents-ship, learn-professions, **w1-requests-materialize** and **w1-pred-to-data** (controller messages, from the LATER list). Still LATER: w1-connectors, deploytargets.
Reports copied into main handoff/ledger: c1fix-{misc,ops,train,web}, leaderlock, llmbase, helptips, bi-semantic, analyst-pivot, agentcore, w1-requests-materialize.

## Conflicts
- i18n JSON: 3-way key merge (union; on value conflicts int22 = nav-personas wording wins: "Transformations", "SQL", "Paneles", "Agents", ...). Some branch bases had invalid JSON at the merge base (conflict markers in their history): merged against an empty base, checked no `_many` keys and no stray keys.
- Shell (App.tsx / routes.ts / Layout.tsx): nav-personas' file taken, every `AreaPlaceholder` replaced by the real page and every `placeholder: true` dropped (Inbox, Requests, Transformations, SQL, Explore, Dashboards, Semantic models, Subscriptions, Agents). AreaPlaceholder is no longer routed (page + test kept).
- trackcompat boards renamed `pages/RunBoards.tsx` / `RunBoardView.tsx` (Run charts, /runs/charts); BI owns `pages/Dashboards.tsx`, `/dashboards`, `/dashboards/:dashboardId`.
- Settings sections from branches moved to the IA: bi-semantic `semantic` -> `/semantic-models` (SemanticModelsPage), analyst-reports `#scheduled-reports` -> `/subscriptions` (SubscriptionsPage), agentcore Models tab `agents` -> `/agents` (agents-ship's Agents page, plus `/agents/:agentId`), byomodel import stays in Models. Links to moved settings (`metrics`, `costs`) point at the pages.
- Caps / usage (config, PlanLimitsRead, web PlanLimits, UsageItem literal + web + UsagePlan label/icon/help): unioned and deduplicated; added the missing pieces (`dashboards`, `saved_queries` usage; pivot, report caps on the web type; transforms/dashboards/saved-query help tips en+es).
- db/models.py class blocks, billing UsageItem blocks, openapi tag dicts, endpoints.ts api objects: reconstructed by hand (both sides kept, one block each).
- tests/_error_codes.py: superset; `scale_dataset_too_large_for_memory` kept (int22 version; analyst-reports dropped it).

## Alembic
One linear chain, 119 revisions, single head **`18ee2bef8677`**, no merge revisions:
`b3d5f7a9c1e2` -> a916cc235fe8 (ui_states) -> b5fb209db1e8 (entity graph) -> b25549feb311 (inbox) -> 9407b9c5d9e8 (transforms) -> 7894a089fea5 (model uploads) -> c4e8a2d6f0b7 (bi-rls) -> d5b7c9e1a3f0 (semantic) -> c4e6a8b0d2f1 (dashboards) -> e7b3d9f1a5c8 (saved queries) -> c4e6a8b0d2f5 (pivots) -> d5f7a9c1e3b5 (reports) -> d3a7c1e5b9f2 (agent runtime) -> 0d0593f1f307 (agents-ship, tuple removed) -> e56a92c1cb12 (requests, 4-parent tuple removed) -> 18ee2bef8677 (pred sink, 5-parent tuple removed). Only `down_revision`/`Revises:` edited; ids unchanged.
int22b-alembic1 (SQLite): upgrade head, downgrade to prod head `e8b2d4f6a1c3`, upgrade head: OK. Postgres still for c3.

## RBAC (central matrix)
Tags classified: model-uploads (model.register; pickle/joblib keep `models.upload_executable` in the handler; byomodel's permissions.py is now documentation), bi-security (settings.manage; embed tokens report.share), semantic-models, dashboards, queries, pivot (analysis.write; query/compile/saved-run, pivot runs, semantic query = workspace.read; dashboard shares report.share), analyst-reports (report.share; preview read), agent-runtime/agent-hooks/agent-gateway (agents-ship's rules; decision route approval.decide), requests/materialize (branch rules). Duplicate dict keys removed. Probe int22b-probe2: 1594 routes, no fallback, no undeclared or duplicate OpenAPI tag, GET non-read only the 4 ADMIN_READS, no LLM write route missing from the demo list.
Base failures fixed: demo restriction for `PUT|DELETE /llm-endpoints/{id}/guardrails`; evidence-packs GET is read-classified (no longer in the GET-not-read list).

## Seams wired
- Row security (bi-rls): `ask_data._prepare(..., viewer)` everywhere (semantic queries, dashboard panels, pivots: these raised TypeError after bi-rls); SQL editor uploads run on `secure_frame`, connection SQL refused to enforced viewers; saved-query panels and report sources pass the viewer through; scheduled reports read with the owner's viewer and **mail on protected data is rendered per recipient** with their own viewer (refused recipients skipped, counted); raw paths guarded via new `bi_security.guard_user_raw` (scale profile / sample preview / pushdown preview, LLM extract preview, data-prep previews; profile/doctor/validation/notebook samples already were; connection SQL preview needs a SQL-run role no enforced role has).
- Dashboard embed page `GET /embed/d/<token>`: bi-rls token kind `dashboard`, live render with the token's viewer as the creator, CSP `frame-ancestors` = token origins, no-store/no-referrer; path redacted in access logs.
- analyst-sql -> dashboards: `api/queries.py` registers the `SavedQueryRunner` (`run_saved_query`, viewer-aware, no request = no rate-limit double count); PanelDialog "saved SQL query" mode (en+es, help tip); global filters now apply to saved-query panel rows on columns the result has (unit test).
- Scheduled reports: ReportSource kinds `saved_query` and `dashboard` (backend + UI picker + source names in the list).
- entity-graph: page URLs match the IA (`/runs/charts/<id>`, `/subscriptions?schedule=`, `/explore?pivot=`); SQL / Explore / Subscriptions open `?query=` / `?pivot=` / `?schedule=`; LineageToggle on DeploymentDetail (overview) and RunDetail.
- inbox-activity: InboxBell mounted in Layout, new `InboxPanel` on Home (direct imports, seams removed); de-transforms `emit_activity` fixed to the real `activity.emit(verb, ...)` signature (it silently failed); agent approval requests and failed scheduled reports emit inbox items; agents-ship/comments emits already matched.
- byomodel: uploaded pickle/joblib read through `artifact_integrity.read_verified` (store signs on write).
- agents-ship chat tokens (`age_...`) stay separate from bi-rls embed tokens (documented in `bi_security/embed.py`), redacted in logs.
- requests-materialize: dashboard "Ask data science" button mounted; dashboards resolved from `pycaret_server.db`.
- pred-to-data: run boards stay "Run charts" at `/runs/charts` (`/runboards[/:id]` redirect); PanelDialog modes metric / saved plan / saved SQL query / deployment numbers, scheduled-report sources metric / saved plan / saved SQL query / dashboard / deployment KPI; its duplicate authz entries dropped (reports writes stay report.share). Controller's gap list: (1) saved-query panels are wired (request-optional `run_saved_query`, render-level rate limit), (2) raw connection SQL is refused to row-security-enforced viewers, (3) done, (4) test_bi_rls green at int22b-py5, (5) EXTRA stored codes verified against every merged branch (none missing).
- test_error_codes: agentcore's `_deny(db, step, code)` collided with the scanner's `_deny` helper (bi-rls): renamed `_deny_step`.
- apps/learn + apps/site: `npm run lint` = `eslint .` with `eslint.config.mjs` (FlatCompat next/core-web-vitals + next/typescript; no new dependency); learn `courses.ts` fixed for `no-assign-module-variable`.
- No `*-E` files tracked. vitest `beforeEach(() => x.mockReset())` sweep: none left; lint guard already in place.

## Checks (Docker rig, labels int22b-*)
| Label | HEAD | What | Result |
|---|---|---|---|
| int22b-1..8 | various | web tsc / eslint while merging | errors fixed as found (HelpId union, settings links, i18n key typing, endpoints.ts block, react-refresh disables) |
| int22b-probe1/2 | ec1067113 | create_app route walk + authz classify + OpenAPI tags + demo list | 1594 routes, 0 fallback, 0 undeclared/duplicate tags, 0 LLM write route missing from demo |
| int22b-alembic1/2 | 345124971 / final | SQLite upgrade head, downgrade e8b2d4f6a1c3, upgrade head | OK, head e56a92c1cb12 |
| int22b-learn2 | ec1067113 | apps/learn lint + typecheck, apps/site lint | all rc 0 |
| int22b-ci4 | f548ba9ec | web tsc -b, eslint --max-warnings 0, full vitest (maxForks 3) | **tsc 0, eslint 0, vitest 3562 passed / 0 failed** |
| int22b-py1 | 53df9d227 | pytest: analyst_reports, authz_routes, bi_rls, dashboards, data_contracts_stored, demo, entity_graph, error_codes, inbox_activity, model_uploads, pivot_api/engine, queries_api/unit, semantic_api/engine, transforms, ui_state, billing | 748 passed, 1 failed (report kinds list grew: test updated) |
| int22b-py2 | ec1067113 | pytest: agent_runtime, agents_ship, requests_materialize, leader_lock (migration chain), int21c_seams (PlanLimits sync), llm_endpoints (demo), evidence | **276 passed, 0 failed** |
| int22b-py3 | 96f7ee8fe | re-run of the files touched after py1 | **hung** in test_analyst_reports: a report-failure `activity.emit` inside the runner's open write transaction waited on the SQLite lock; fixed (emit after commit; agent approvals end the read first) |
| int22b-py4 | fix | test_analyst_reports (thread timeout) | **41 passed** |
| int22b-py5 | 52744fcd2 | authz_routes, demo, error_codes, bi_rls, dashboards, agent_runtime | 227 passed, 5 failed (all test_error_codes: `_deny` name clash, fixed) |
| int22b-py6 | 52744fcd2 | queries_api, pivot_api, dataprep_api, llm_extract, scale_api, entity_graph | **160 passed, 0 failed** |
| int22b-probe3 | after pred-to-data | route walk + Alembic up/down/up (SQLite) | 1609 routes, 0 fallback, 0 tag issues, head 18ee2bef8677 |
| int22b-py7 | after pred-to-data | pred_sink, write_frame, error_codes, authz_routes, analyst_reports, demo | 212 passed, 1 failed (orphan string `report_rls_denied`: the code is raised again) |
| int22b-py8 | after pred-to-data | dashboards, queries_api, bi_rls, billing, int21c_seams | **199 passed, 0 failed** |
| int22b-ci5/ci6 | after pred-to-data | web full vitest / tsc + eslint after the import fix | vitest **3597 passed, 0 failed**; tsc 0, eslint 0 (ci6) |
| int22b-py9 | final | error_codes + analyst_reports | **48 passed, 0 failed** |

Tests changed deliberately: App.routing / Layout / personas (former placeholders are real pages), RunBoards rename, dashboards fake runner accepts `viewer`, transforms/explore i18n tests read `es` through a map, report kinds list. New: saved-query panel filters, runner registration, report source kinds, panel 'query' mode helper.

## Not done / for c3 and later
- Full API / engine / MCP / SDK suites and Alembic on Postgres: campaign c3 (controller).
- LATER branches not merged: w1-connectors, deploytargets, w1-pred-to-data.
- Global filters on saved-query panels filter the rows the query returned (after its row cap), not inside the SQL.
- Emailed reports on protected data re-run the source once per enforced recipient (cost grows with recipients; capped by report recipient limits).
- Webhook payloads of scheduled reports carry the owner's view (webhooks are workspace-level integrations).
- Watch for the same pattern elsewhere: `activity.emit` opens its own session, so callers must not hold an open write transaction (SQLite waits forever; Postgres row locks could too).
- `activity.links` asks `entities.url_for`, which entity-graph does not export: inbox links fall back to activity's own path table.
- Embed page `/embed/d/<token>` has no automated test yet (manual: mint a dashboard token in Settings > Security, open it from an allowed origin).
- Notify workforceai-9c: learn-professions (tracks + apps/learn/content/tracks-coverage.md) is integrated on feat/studio-v2-int22.
