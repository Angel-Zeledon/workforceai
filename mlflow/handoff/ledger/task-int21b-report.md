# task-int21b report (INT21b integrator)

The work is on branch `feat/studio-v2-int21` in worktree `.worktrees/sv2-int21`. It started from main `aec5584b3` (int20 `622b4f92` plus `handoff/`). Nothing was pushed, nothing on main was touched, and nothing was deployed.

**Nothing was run.** No pytest, vitest, tsc, ruff suite or site build ran. The only checks were static, run after every commit:
- `ast.parse` and `compile()` of the changed .py files, with warnings as errors
- `json.load` of the changed .json files
- no conflict markers
- no control bytes below 0x20 other than TAB and LF in added lines
- Alembic: one head, one root, no duplicate ids, no missing parents

After the merges I also ran these targeted scans:
- ruff F811/F821/F823/F401 on the 353 changed .py files
- a scan for duplicate TS identifiers
- en/es key parity

## Merge table

| # | Branch | sha merged | Merge commit | Conflicts / resolution |
|---|---|---|---|---|
| 1 | reasoncodes | b70c82e8 | c58a226e3 | Locale JSON: 3-way key merge. db `__init__`/models and MCP files: union. Docs moved to `model-validation/reason-codes` (en+es, links updated). Migration id collision with wsowner `a7c3e9b1d5f2`: renamed to **65138dce9648**. docs/revamp edit reverted. |
| 2 | fairness2 | 29391996 | ba2100ed6 | models/notifications/scheduler merged node by node. TrialDetail: FairnessDecisionPanel plus the backtest tab plus uplift `preferTreatment`. Nav: `model-validation/fairness-at-the-decision`. |
| 3 | evidence | 5a86b02a | ebd9a5ffa | Unions. `types.ts` hunk closed. Docs moved from `guides/model-validation/` into the single **Model validation** nav section (6 items). docs/revamp reverted. |
| 4 | finetune | 814c78f4 | 20b174cc9 | test_tools merged node by node; blank lines restored before `@respx.mock`. |
| 5 | labeling | e52bac0b | ec77ff95d | config, app, SDK client and MCP: union. |
| 6 | dataval | 30e8e8c7 | e4c2e9b73 | notifications: restored the `_email_validation_monitoring` tail. DataProfile keeps DriversPanel `prefer` and adds the checks/versions tabs. |
| 7 | featstore | 732b7d6f | 449dad145 | endpoints: fixed the `fairness_check` type union and the `fairnessMonitorApi` closer. AllDatasets imports fixed. A test closer fixed. |
| 8 | genaiops | 6127d563 | 687dd6fbc | billing UsageItem re-closed. MCP backtest summary closed. RegisteredModels tabs: finetune, prompts and traces. |
| 9 | dltrain | 636da8d5 | 9ef9d384a | UsageItem `unit` gains `hours`. HelpTip union fixed. Duplicate es `mcp/server.mdx` sourceHash removed. Branch report taken. |
| 10 | tracksrv | aa6838bc | e8b33a0fc | Sidebar: 9 stable items (Layout and stableNav tests updated). ProjectRuns tracking/training tabs. `plans._artifact_bytes` sums every artifact kind. app.py router order. Genai migration tests de-hardcoded. |
| 11 | hpo | 16b8ba4d | 89374d12b | agents `try_claim` now claims `trial`, `hpo_worker` and agent-side kinds. App/endpoints/types closers. |
| 12 | serving | c2b9f855 | 0212c7391 | types.ts = ours plus the serving block. `hpoApi` closed. WorkspaceSettings `compute` shows agents and serving. |
| 13 | monitor2 | e80dd11b | b0af83b0a | MCP INSTRUCTIONS paragraph rewritten once for monitoring, serving, hpo, training and tracking. docs/revamp reverted. |
| 14 | pipedag | f2defb7e | 1d9fbb6c7 | MCP server.py and SDK resources.py rebuilt (ours plus pipedag additions). Orchestration router placed before `tracking_compat`. |
| 15 | notebooks | ca47edba | b75908e2d | SDK resources: notebooks block and errors import. client.py import order. A literal CR in `infra/notebooks/05-check-app-origin.sh` replaced with `printf '\r'`. |
| fix | — | — | efd4a622f | SDK `_http.py`: duplicate `content` param (tracksrv + dltrain) removed. The validator `ValidationSettings` TS type clash was renamed `ModelValidationSettings`. 5 Spanish `_many` keys removed (they were already on main). |

**Refs that moved after they were merged.** Other agents kept committing, so these commits are not in INT21b:
- **genaiops** has 5 new commits (ref now `1eff7893`).
- **hpo** has 3 new commits (ref now `2108a4b4`).
- dltrain, tracksrv and notebooks have none.

## Migrations

The chain is linear and its head is **n1b3d5f7a9c2**: 92 revisions, root `9f9b7c770df0`.

```
n1b3d5f7a9c2 (notebooks) <- f7d2a4c6e8b1 (pipedag) <- b8d4f2a6c1e9 (monitor2) <- b8d2f4a6c1e3 (serving)
<- a7d3b1c9e5f2 (hpo) <- c4e8a2f6d1b3 (tracksrv) <- d7e1a3c5b9f2 (dltrain) <- 669f2c9722ec <- a4d9e2c7f1b8 (genaiops)
<- a9f4c2e6b8d1 (featstore) <- f3d7b1a9c5e2 (dataval) <- a7d3e9c1b5f2 (labeling) <- fa1e7c3b9d21 (finetune)
<- e7c3a9b1d5f2 (evidence) <- d3a5c7e9b1f2 (fairness2) <- 65138dce9648 (reasoncodes, renamed)
<- a7d3e9c1b5f4 (validator, INT21a head) <- ... <- f1a3c5e7b9d2 (int20)
```

- Every branch's root migration was re-chained onto the head current at its merge.
- The seam work added no migrations.
- `test_genai_prompts.py` and `test_genai_settings.py` no longer hardcode their parent.

## Seams

All of these are done. Each has its own commit, and each comes with tests that are written but not run.

| Seam | Commit | What |
|---|---|---|
| pipedag ↔ dataval | bc22ad8f5 | `validate` with `suite_id` runs the dataval suite: it checks the daily cap, then `evaluate_suite(stage="manual", notify=False)`. pass/warn count as passed, and the run id is the report id. |
| pipedag ↔ dltrain | bc22ad8f5 | The `python` step and `train` mode `custom` submit a dltrain training job: git source, `python script.py` or `module:function`, args as hyperparameters, agent, project (default: the oldest). Job states are mapped, cancel is passed through, and the output carries the training job, tracking run, package and metrics. New catalog params: `project_id`, `environment_id`, `register_name`. |
| hpo ↔ dltrain | bc22ad8f5 | Launcher kind `training_job`: one dltrain job per trial. Intermediate values come from `TrackingMetric` (the first objective) and final values from the last logged metrics. `training_job_limit` / `training_jobs_busy` mean wait and retry. `hpo/runner.py` passes `_study_id`, `_project_id` and `_user_id`. |
| finetune ↔ dltrain | bc22ad8f5 | `DltrainFinetuneSubmitter` runs `train_script` as a dltrain job on the chosen agent. Its source is a tiny runner bundle (one per workspace) and its input is the data source. `serve` requests keep the `jobs` row. dltrain has new log/finish listener hooks. `@@FT` progress and the new `@@FT {"result": ...}` line (printed by `train_script.write_result`) feed `record_progress` / `record_result`, and a job that ends without a result is recorded as a failure. |
| Install | bc22ad8f5 | `pycaret_server/seams.py`, with an idempotent `install()` called from `create_app`, from the pipedag getters, `finetune.get_submitter` and the hpo runner. It never overrides an explicit `set_*`. The existing finetune and pipedag tests are pinned to the plain backends (b1ac418bc). |
| Hash chains | 75094d529 | `validation_events` keeps its own chain. Each event must also have its audit_logs row: same hash, intact in `db.audit_chain` (the chain evidence verifies). Rows purged by audit retention are tolerated. `chain_ok` and `GET /validations/{id}` are unchanged. Docs en+es. |
| Evidence providers | f3d18e17a | New `evidence/integrations.py`: `valreport` (final reports as JSON and PDF), `independent_validation`, `fairness_decision` (summary plus scheduled checks), `reason_codes`, `backtests`. Docs table en+es. |
| reasoncodes → crm_push | 725aa45a3 | Optional `reasons_field`. Each "no" gets `CODE: text \| ...` built from the `flatten` columns; everyone else gets the field emptied, and opted-out people are cleared too. Warning `no_reason_codes`. UI checkbox plus HelpTip en+es. |
| backtest → evalfix | d1b5b9a08 | `runs.same_holdout.pr_auc_class` is shared. The backtest default class is `api.impact.default_positive` with the run's `positive_class`. |
| OpenAPI tags | — | AST audit: every router tag is registered with a description. The 5 "unregistered" hits are registry model tags, not OpenAPI tags. `workspace-ownership` is registered but no router uses it (harmless). |
| Evaluation caps | 3b9fa1712 | `PlanLimitsRead` dropped 32 `PlanLimits` fields, so the limits API never showed them (pipelines, notebooks, labeling, dataval, tracking imports, explanations and older ones). All are added, the TS type too, and a test keeps them in step. Every merged feature has caps in the `evaluation` dict. |
| Wording | bdc4f0532 | "plan quota(s)" → "evaluation caps" in the MCP instructions, docstrings, README and devpath. Billing tag reworded; two comments. "ask sales@mlflow.es for a license" is the convention already on main, so it stays. |
| Validator gate | 0ca328098 | New `validation.may_become_current` wraps `require_validated`. The paths below now go through the gate (detail after this table). |

What the validator gate now covers:
- **Registrations:** promoted trials (which covers hpo_fit), fine-tune register and import, dltrain packages and imports. While validation is required, a new version stays staging and does not become current; fine-tune and dltrain also open a validation request.
- **Serving rollouts:** `require_validated` at start (an override is accepted there) and on resume/advance (an override given at start counts).
- **pipedag `deploy`:** while validation is required, it parks the model as a challenger with a validation request.
- **Backtest retrain:** it only starts a run, so it is covered by the paths above.

Not done:
- The pipedag `notebook` step kind → `notebooks.jobs.submit_run` (from the notebooks report). It was not in the INT21b list.

## Release notes

`handoff/ledger/release-notes-int21.md` has an INT21b block:
- One section per merged branch. Text comes from each report's "Release-note text" or from the reverted docs/revamp captures.
- Drafted from the branch reports: finetune, serving, notebooks and fairness2 (merged here), plus backtest, crmsync, klaviyo, valreport and validator.
- An "INT21b seams" section.

## New env vars (PYCARET_ prefix)

These are the 169 new Settings fields since main, grouped:
- **reasoncodes:** `REASONCODES_MAX_EVALS`, `_MAX_SECONDS`, `_REFERENCE_ROWS`, `_PREVIEW_ROWS`, plus `RATE_LIMIT_REASONCODES[_CHECK|_WINDOW_SECONDS]`.
- **explain / rai:** `EXPLAIN_MAX_ROWS`, `_MAX_EVALS`, `_MAX_SECONDS`, `_BACKGROUND_ROWS`, `_TOP_FEATURES`, plus `RATE_LIMIT_EXPLAIN[_DEMO]` and `RATE_LIMIT_RAI[_DEMO|_WINDOW_SECONDS]`.
- **evidence:** `EVIDENCE_SIGNING_KEY` (set it in production; packs are signed with it), `EVIDENCE_PACK_MAX_MB`, `_FILE_MAX_MB`, `_WORKERS`, `_AUDIT_MAX_ROWS`, plus `RATE_LIMIT_EVIDENCE_GENERATE|_WINDOW_SECONDS|_VERIFY`.
- **finetune:** `FINETUNE_ENABLED`, `_MAX_ROWS`, `_MIN_ROWS`, `_MAX_ACTIVE_PER_WORKSPACE`, `_MAX_HISTORY_POINTS`, `_MAX_RESULT_BYTES`, `_CREATE_PER_HOUR`, `_HOSTED_MAX_BYTES`, `_HUB_LOOKUPS_PER_HOUR`.
- **labeling:** `LABELING_MAX_ITEMS`, `_MAX_PROJECTS_PER_WORKSPACE`, `_MAX_MEMBERS_PER_PROJECT`, `_MAX_SOURCE_BYTES`, `_RATE_MANAGE_PER_MINUTE`, `_RATE_WORK_PER_MINUTE`, `GROUND_TRUTH_MAX_PER_CALL`.
- **dataval:** `VALIDATION_MAX_ROWS`, `VALIDATION_RUNS_PER_MINUTE`.
- **featstore:** `RATE_LIMIT_FEATSTORE_BUILD|_ONLINE[_WINDOW_SECONDS]`.
- **genaiops:** `GENAI_ENABLED`, `GENAI_TRACE_PLATFORM`, `GENAI_TRACE_[MAX_]RETENTION_DAYS`, `GENAI_MAX_*` (request bytes, spans, payload, attributes, events, prompts, versions, template chars, links, online rules, mask rules), `GENAI_INGEST_PER_MINUTE`, `GENAI_JUDGE_*` (max traces, max active, start/min, default and max budget USD), `GENAI_EXPORT_MAX_ROWS|_PER_MINUTE`, `GENAI_ONLINE_ENABLED|_SETTLE_SECONDS|_MAX_PER_TICK|_INTERVAL_SECONDS`.
- **dltrain:** `DLTRAIN_MAX_ACTIVE_JOBS_PER_WORKSPACE`, `_MAX_NODES`, `_MAX_GPUS_PER_NODE`, `_MAX_TIMEOUT_SECONDS`, `_MAX_BUNDLE_BYTES|_FILES|_UNPACKED_BYTES`, `_MAX_PACKAGE_BYTES`, `_MAX_MANIFEST_BYTES`, `_MAX_LOG_LINES_PER_JOB`, `_MAX_LOG_BYTES_PER_JOB`, `_MAX_ENVIRONMENTS_PER_WORKSPACE`, `_MAX_SPEC_BYTES`, `_PREDICT_MAX_ROWS`, `_PREDICT_TIMEOUT_SECONDS`, plus `RATE_LIMIT_TRAINING_JOBS`, `_PACKAGE_IMPORTS`, `_PACKAGE_PREDICT`. Agent side (not PYCARET_): `MLFLOW_AGENT_ADVERTISE_ADDR`, `MLFLOW_AGENT_CAPABILITIES`, `MLFLOW_AGENT_DOCKER`, `MLFLOW_AGENT_ENV_CACHE`. Job env: `MLFLOW_HYPERPARAMETERS`, `MLFLOW_CONN_*`.
- **tracksrv:** `TRACKING_MAX_*` (notes, inputs, input JSON, experiment tags, nesting, search results, compare runs, logged models, files per model, reports, report versions/bytes/blocks, imports per day), `TRACKING_PREVIEW_MAX_BYTES|_CSV_ROWS`, `TRACKING_PRESIGN_SECONDS`, `TRACKING_IMPORT_MAX_RUNS|_UPLOAD_BYTES|_TIMEOUT_SECONDS|_ALLOW_PRIVATE`. Client: `MLFLOW_TRACKING_URI`, `MLFLOW_TRACKING_TOKEN`.
- **serving:** `SERVING_RUNTIME_LAUNCHER`, `_URL_TEMPLATE`, `_TOKEN`, `_CONNECT_TIMEOUT_SECONDS`, `_TIMEOUT_SECONDS`, `_MAX_MODELS`, `_PORT_BASE`, `SERVING_METRICS_OPEN`, `SERVING_TICK_SECONDS`, `ASYNC_PREDICT_MAX_ROWS|_TTL_HOURS|_MAX_PENDING`, `STREAM_ALLOWED_HOSTS`, `STREAM_MAX_ROWS_PER_MESSAGE|_MAX_BATCH|_MAX_PER_SECOND|_MAX_CONSUMERS_SELF_HOSTED`, `STREAM_CONSUMERS_IN_API`, `LOAD_TEST_MAX_REQUESTS|_MAX_CONCURRENCY`, plus `RATE_LIMIT_ASYNC_PREDICT[_WINDOW_SECONDS]` and `RATE_LIMIT_LOAD_TEST[_WINDOW_SECONDS]`.
- **monitor2:** `RATE_LIMIT_MONITOR_RUN`.
- **pipedag:** `PIPEDAG_MAX_PARALLEL`, `_STALE_RUN_SECONDS`, `_LOG_BYTES`, `SCHEDULER_LEADER_LOCK`, `SCHEDULER_LEASE_SECONDS` (needed with several API replicas).
- **notebooks:** `NOTEBOOK_SERVERS_ENABLED`, `NOTEBOOK_SERVER_RUNTIME|_IMAGE|_ORIGIN|_IDLE_DEFAULT|MIN|MAX_SECONDS|_MAX_HOURS|_KEY_TTL_SECONDS|_START_TIMEOUT_SECONDS|_MAX_PER_WORKSPACE|_REAP_INTERVAL_SECONDS`, `NOTEBOOK_PROXY_TICKET_TTL_SECONDS|_MAX_BODY_BYTES`, `NOTEBOOK_TUNNEL_BROKER|_OWNER_TTL_SECONDS`, `NOTEBOOK_SIZES_JSON`, `NOTEBOOK_JOB_MAX_SECONDS|_MAX_OUTPUT_BYTES|_MAX_PARAMETERS_BYTES`, `NOTEBOOK_VERSIONS_MAX`, `NOTEBOOK_LITE_KEY_TTL_SECONDS`, `DEVICE_CODE_TTL_SECONDS`, `DEVICE_POLL_INTERVAL_SECONDS`.

## New dependencies and licenses

All are optional or isolated. The API server gets no new required dependency.

| Package | Version | License | Where |
|---|---|---|---|
| cmaes | >=0.11 (py>=3.11) | MIT | engine `tuning` extra (hpo) |
| confluent-kafka | >=2.3 | Apache-2.0 (librdkafka BSD-2) | API optional extra `kafka` (serving), lazy import |
| psutil | >=5.9 | BSD-3-Clause | SDK optional extra `system` (tracksrv) |
| httpx | >=0.27 | BSD-3-Clause | new packages `airflow-provider-mymlflow`, `prefect-mymlflow` (pipedag; MIT; "Private :: Do Not Upload") |
| apache-airflow / prefect | >=2.7 / any | Apache-2.0 | optional extras of those two packages |
| jupyterlab, jupyter-server, ipykernel, papermill, nbclient; code-server (optional) | image only | BSD-3 / MIT | notebook server image |
| torch, transformers, peft, trl, bitsandbytes, datasets | agent only, not pinned | Apache-2.0 / MIT | finetune script on GPU agents (operator installs) |
| nvidia/cuda base image | operator-built | NVIDIA DL Container License | dltrain CUDA Dockerfile (not shipped) |

- `uv.lock` was not regenerated.
- CLAUDE.md asks for a DECISIONS.md entry per new top-level dependency, but docs/revamp is off limits. The owner must add those entries.

## Risks for the test campaign

1. **Nothing has ever run together.** Every merged branch was "written, not run", and so is every seam. Expect import errors, fixture clashes and drift in the tests.
2. **Seams change defaults at app start.**
   - finetune now submits dltrain jobs. It needs a project in the workspace, the creator still active, and the dltrain checks: environment optional, `agent_ids`, the GPU cap.
   - pipedag custom steps need a git repository registered in dltrain.
   - Tests that expected `pipeline_custom_jobs_unavailable` or `agent_command` rows were pinned, but other tests may assume the old defaults.
   - The `@@FT` result line is capped at 4000 characters per log line, so only 5 short samples travel; the full samples stay in `out/result.json`.
3. **Validator gate on registration.** With validation required, new versions no longer become current, and `may_become_current` needs a version id that `resolve_subject` can find.
4. **Validation `chain_ok` depends on audit rows.** A workspace whose audit chain is broken elsewhere still passes. Only the anchor rows are checked, by recomputing their hash.
5. **Refs advanced after merge:** genaiops (+5) and hpo (+3). INT21c should merge them; dltrain, tracksrv and notebooks are current.
6. **Sidebar is now 9 stable items** (owner decision pending). Layout and stableNav tests were updated.
7. **Notebooks migration id `n1b3d5f7a9c2` is not hex.** Alembic accepts it.
8. **Mid-file TS imports and several large manual rebuilds:** MCP `server.py`, SDK `resources.py`, `types.ts`. A typecheck is the first thing to run.
9. **ruff F401/F811 leftovers** (unused imports, fixture redefinitions) were left as they are.
10. **The genai migration tests were edited.** Other tests (`test_actmon_runs`, `test_crm_push`) still reference older fixed ids.
11. **INT21a risks still stand:**
    - wsowner 409 when removing or demoting a creator
    - llmconf renames the `<p>confidence` column
    - MCP READ_ONLY and tool counts changed
    - valreport and validator TS was never typechecked
    - metrics TOOL_SCOPES entries missing
12. **Evidence providers read real records with no recomputation.** valreport PDF render failures are only noted, but a broken import inside a provider marks that provider `failed`.
13. **crm_push `reasons_field`:** HubSpot needs the `mymlflow_reasons` property created first (Klaviyo creates it itself).

## Final state

- HEAD of `feat/studio-v2-int21`: **8e3bde602**. That is the commit of this report; the copy in the worktree says the same apart from this line.
- Alembic head: **n1b3d5f7a9c2**.
