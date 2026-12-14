# task-int21c report (INT21c integrator)

The work is on branch `feat/studio-v2-int21` in worktree `.worktrees/sv2-int21`. It started at INT21b `8e3bde602`, with Alembic head `n1b3d5f7a9c2` and 92 revisions. Nothing was pushed, nothing on main was touched, nothing was deployed, and docs/revamp is unchanged.

Checks were static after every commit (`/tmp/int21c/check.sh`):
- `ast.parse` and `compile()` with warnings as errors
- `json.load`
- no conflict markers
- no control bytes
- Alembic: one head and one root, no duplicate ids, no missing parents

At the end I ran ruff with the F rules on the 151 changed .py files. It found no undefined names, plus 9 unused-import and unused-variable leftovers, listed under Risks. The only things executed were the two Docker checks in the brief, both on the committed HEAD:

- **tsc** (`run-node.sh int21c-tsc`, HEAD `97f70f465`): EXIT 2, with 33 errors, all syntax errors in three files. All three were already at the INT21b HEAD `8e3bde602`:
  - `runsQuery.ts`: backslash escapes lost in `quoteKey`/`quoteValue`, from tracksrv.
  - `FeatureStore.test.tsx`: an apostrophe inside a single-quoted test name.
  - `types.ts`: a stray `}` after `HpoDefaults`.

  They are fixed in `d049b7c28`. tsc stops at syntax errors, so **type errors behind them have not been seen yet**. A re-run (`logs/int21c-tsc2.txt`) is queued with `nohup`, on the reserved slot (`MAXSLOTS=4`); it starts when the import smoke releases the slot.
- **Import smoke** (`run-py.sh int21c-import`): **NOT RUN.** The image build failed with RC 9 (`failed to solve: Canceled: context canceled`). Its `docker build` of `mymlflow-pytest:fe2857a267ea` (the new lock) finished `uv sync` in 6 minutes. It has then been stuck at "exporting layers" for about 3 hours. Two other builds are exporting at the same time, one of them camp1's build of the same tag, and the Docker daemon is barely responsive (`docker run alpine df` did not answer in 2 minutes). Re-run `run-py.sh <wt> int21c-import ...` once the daemon is free; `logs/int21c-import.txt` was never written.

## Merge table

| Branch | Ref merged | Merge commit | Notes |
|---|---|---|---|
| genaiops (follow-ups) | `1eff7893` | `cae273343` | Unions: billing `online_evals` item, UsagePlan, `types.ts`, MCP scopes/READ_ONLY, `test_tools.py` (+`@respx.mock`), locales. |
| hpo (follow-ups) | `2108a4b4` | `26d04c740` | Only `help/runs.json` keys. |
| scale | `461a44e7` | `caf99c2ad` | Migration `9c358a07e5db` re-chained onto `n1b3d5f7a9c2`. Unions: PlanLimits, Settings, app scheduler, factory, SDK, UsagePlan, connectionForm. Brought `--extra scale` in Dockerfile.api. |
| integrations | `ad62f1ca` | `bde6fe86c` | Spark and Databricks kept as two kinds. sql_guard: backticks for both, forbidden lists chained, `$` guard not applied to databricks (as in the branch). Its docs/revamp edit was reverted. |
| automlplus | `4093e5e6` | `37ef9cd59` | orchestrator: resampling check covers random/grid/optuna/hpo. Unions: AutoML caps, routers, usage items, HelpTip ids. |
| repro | `2c793ce6` | `f652e76e7` | Migration `f7d2b4a6c8e1` re-chained onto `9c358a07e5db`. models.py: ours plus repro's table block appended. Cost accrual job placed after the notebook reaper. |
| dltrain / tracksrv / notebooks | unchanged | n/a | Refs did not move since INT21b; not re-merged. |
| platform | n/a | n/a | Not merged (brief). |

## Migrations

- 94 revisions, one root `9f9b7c770df0`, one head **`f7d2b4a6c8e1`**.
- Chain tail: `f7d2b4a6c8e1` (repro) <- `9c358a07e5db` (scale) <- `n1b3d5f7a9c2` (notebooks) <- ... (as in INT21b).
- `test_scale_core.py` and `test_repro_costs_migration.py` now check "single head and on the chain": they walk down from the head to their revision instead of pinning a head id.

## Seams (one commit each, tests written, not run)

| Seam | Commit | What |
|---|---|---|
| tracksrv -> repro | `f8889ec63` | See "tracksrv -> repro" below. |
| repro <-> dataval | `cd941f642` | `seams.install()` registers `dataval_dataset_version`: `Dataset.content_hash` bare or `sha256:`, newest first, "held" versions last. |
| notebooks <-> costs | `cd941f642` | See "notebooks <-> costs" below. |
| hpo <-> scale | `cd941f642` | See "hpo <-> scale" below. |
| pipedag `notebook` step | `57540c429` | See "pipedag `notebook` step" below. |
| automlplus -> validator gate | `063d11a54` | See "automlplus -> validator gate" below. |
| serving per decisions 2026-12-09 | `063d11a54` | See "serving per decisions 2026-12-09" below. |
| evaluation caps | `5ef00b5d6` | See "evaluation caps" below. |
| sidebar | `3af2cf624` | 9 items stay, per the owner decision. Mobile uses 4 fixed tabs plus More: five equal slots with truncating labels. The More sheet is `max-h-[85vh] overflow-y-auto`. New Layout test: each of the 9 items appears exactly once across the tabs and the sheet. |
| TS syntax fixes | `d049b7c28` | Three syntax errors from INT21b merges (see checks above). |
| uv.lock | `3bd051355` | Regenerated in Docker (`uv lock`); `uv lock --check` passes. Dockerfile.api ships `--extra scale`. |

**tracksrv -> repro**
- `POST /tracking/runs` and `runs/create` accept `repro`; `tracking/repro_hook.record_on_create` stores it.
- The SDK `start_run(log_repro=None, data_path=None)` sends it for top-level runs (off with `MLFLOW_ES_LOG_REPRO=0`).
- A failure never blocks the run: the reply gets `repro.error`.

**notebooks <-> costs**
- `check_notebook_start` runs before a new notebook session (a reused session is not gated) and before a notebook server starts.
- `stop_idle_notebooks` is plugged in as a separate *server* stopper (`set_server_idle_stopper`), because its signature takes servers, not sessions. The session stopper is unchanged.
- Scheduler job `system:notebook-idle-stop` runs every 15 minutes, only when `PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS` > 0. It was removed from cost accrual.

**hpo <-> scale**
- New TrialLauncher `scale_backend`. It runs `backend.map(fn, [params])` in a thread; cancel is supported.
- `fn` must be listed in `PYCARET_HPO_SCALE_FUNCTIONS` (operator allow-list). Study creation checks the backend and the function: 422 `hpo_scale_backend_unknown` / `hpo_scale_function_not_allowed`, en+es.

**pipedag `notebook` step**
- New step type (catalog plus handler). It runs `notebooks.jobs.submit_run` with `trigger="pipeline"`, filed under the person who started the pipeline run, else the pipeline owner.
- It polls the `NotebookRun`, cancels it when the step is cancelled, and is cacheable.
- `notebook_servers_disabled` maps to `pipeline_notebooks_unavailable` (new code, en+es). Other errors map to `pipeline_step_failed`, retryable for 409/429/5xx.
- Also updated: the UI fallback list and the orchestration docs en+es (es re-stamped).

**automlplus -> validator gate**
- The AutoML challenger path was already gated: `promote_trial` calls `validation.may_become_current`, and `add_challenger` calls `require_validated` for split.
- Now an owner's `emergency_override` is passed through, and a test pins both gates.

**serving per decisions 2026-12-09**
- `launcher.start_active_runtimes` starts at boot the runtimes of active dedicated deployments (`process` launcher). One failure never blocks the others or the boot. The others still start on demand.
- Rollouts with approvals on were refused (`rollout_needs_approval_off`, now removed). They are now allowed once the challenger is approved: `require_approved_for_traffic` at start, resume and advance. The validator gate is unchanged.
- `test_serving_api` was updated.

**evaluation caps**
- `PlanLimitsRead` gains `max_scale_rows`, `max_scale_batch_rows`, `max_integration_connections` and `max_integration_import_bytes`. The INT21b sync test was failing on them.
- The web `PlanLimits` type gains those, the 4 AutoML caps and 7 older fields it never had.
- Usage page: a new "Cloud connections" meter, plus help for it and the two AutoML meters. The AutoML meters had none, which breaks the `satisfies Record` in `QUOTA_HELP` under tsc.
- `UsageItem` literal gains `finetune_jobs`. The item was built but rejected by pydantic.
- New test keeps `PlanLimitsRead` and the `UsageItem` keys in step with `types.ts`.

## Env vars for deploy

All are optional with defaults. New since INT21b, PYCARET_ prefix:
- **scale:**
  - `SCALE_PARTITION_ROWS`, `SCALE_EXTRACT_CHUNK_ROWS`, `SCALE_EXTRACT_MAX_ROWS`, `SCALE_EXTRACT_TIMEOUT_SECONDS`
  - `SCALE_MEMORY_BUDGET_BYTES`, `SCALE_PANDAS_OVERHEAD`, `SCALE_LOCAL_CACHE_DIR`, `SCALE_LOCAL_CACHE_MAX_BYTES`
  - `SCALE_DUCKDB_MEMORY_BYTES`, `SCALE_DUCKDB_THREADS`
  - `SCALE_AUTOML_SAMPLE_ROWS`, `SCALE_AUTOML_SAMPLE_MAX_ROWS`, `SCALE_STRATIFIED_MIN_PER_CLASS`
  - `SCALE_FULL_FIT_MAX_EPOCHS`, `SCALE_FULL_FIT_VALIDATION_ROWS`
  - `SCALE_DASK_SCHEDULER`, `SCALE_RAY_ADDRESS`
  - `SCALE_BATCH_PARTITION_ROWS`, `SCALE_BATCH_MAX_ROWS`, `SCALE_LOCAL_PARALLELISM`
  - `SCALE_TASK_LEASE_SECONDS`, `SCALE_TASK_MAX_ATTEMPTS`
  - `SCALE_MONITOR_SAMPLE_ROWS`, `SCALE_SYNC_SAMPLE_MAX_ROWS`, `SCALE_SWEEP_INTERVAL_SECONDS`
  - `SCALE_MAX_ACTIVE_JOBS_PER_WORKSPACE`
  - `RATE_LIMIT_SCALE_USER`, `RATE_LIMIT_SCALE_WINDOW_SECONDS`
- **integrations:**
  - `OBJECT_ALLOW_AMBIENT_CREDENTIALS` (default off: keep it off on shared servers), `OBJECT_AMBIENT_SCOPES`
  - `OBJECT_MAX_BYTES`, `OBJECT_MAX_FILES`, `OBJECT_MAX_PREVIEW_BYTES`, `OBJECT_BROWSE_PAGE_SIZE`
  - `HF_IMPORT_MAX_ROWS`, `HF_MODEL_MAX_BYTES`
  - `WANDB_IMPORT_MAX_RUNS`, `WANDB_IMPORT_MAX_POINTS`
- **automlplus:** `AUTOML_AUTOPILOT_SAMPLE`, `AUTOML_AUTOPILOT_TOP`, `AUTOML_COMPREHENSIVE_TOP`, `AUTOML_MIN_SAMPLE_ROWS`, `AUTOML_FULL_DATA_BELOW_ROWS`, `AUTOML_MIN_ROWS_PER_CLASS`.
- **repro / costs:** `COST_NOTEBOOK_IDLE_STOP_HOURS` (0 = off; >0 schedules `system:notebook-idle-stop`).
- **hpo <-> scale:** `HPO_SCALE_FUNCTIONS` (comma list of `module:function` allowed for the `scale_backend` launcher; empty = none).
- **SDK side (not PYCARET_):** `MLFLOW_ES_LOG_REPRO` (0/false/no/off disables provenance on `start_run`).
- **New evaluation caps** (PlanLimits, `evaluation` values):
  - `max_scale_rows` 2,000,000; `max_scale_batch_rows` 1,000,000
  - `max_integration_connections` 10; `max_integration_import_bytes` 200 MB
  - `max_automl_models` 30 and `max_automl_minutes` 60 per run
  - `max_automl_runs_per_day` 5 and `max_automl_minutes_per_day` 120 per workspace
  - `max_reproductions_per_day`, `max_cost_budgets`
  - `max_online_evals_per_day`, `max_online_rules`
- **Still set:** the full INT21b list (169 fields), in `task-int21b-report.md` § "New env vars".

## Deps

See `handoff/ledger/deps-int21.md`. In short:
- **scale:** duckdb (MIT, in the image), dask (BSD-3), ray and pyspark (Apache-2.0).
- **integrations:** GCS, Databricks, deltalake and HF (Apache-2.0); Azure, wandb and comet-ml (MIT); moto (test only).
- **Flag:** `everett` (MPL-2.0) arrives through comet-ml (the optional `comet` extra, not in the image). The owner decides whether to accept it or drop the extra.
- **fsspec** moved down from 2026.9.0 to 2026.6.0, because `datasets` caps it.
- The DECISIONS.md ADRs per dependency are for the owner (docs/revamp is off limits).

## Risks for the test campaign

1. **Nothing ran except the two Docker checks.** Every merged branch and every seam is "written, not run". scale, automlplus and repro were wrapped up early by their own sessions.
2. **The AutoML daily cap is counted per workspace,** per the decision and the code. The comment in `config.py` still says "per user".
3. **Spark and Databricks are separate kinds.** Databricks is not in `_DOLLAR_DIALECTS`, as in the integrations branch. Check that the SQL guard behaves the same for both.
4. **Notebook sessions vs servers.** Idle stop now covers servers through the new server stopper. The `NotebookSession` stopper is unchanged. Starting a session that is reused skips the budget check.
5. **The `scale_backend` HPO launcher runs operator code in the API process** (thread). It is opt-in through `PYCARET_HPO_SCALE_FUNCTIONS` only.
6. **Boot start of runtimes spawns child processes during lifespan** (`process` launcher only). Many active dedicated deployments mean many processes at start.
7. **Rollouts under approvals are now allowed** when the challenger is approved. `model_is_approved` accepts any approved request for that pipeline in the workspace, not only one for this deployment.
8. **The usage endpoint had a latent pydantic error** (`finetune_jobs` key). Tests that called `/billing/usage` with limits on would have failed before this fix.
9. **ruff leftovers** (unused, harmless):
   - `mcp-server/server.py`: `time` imported twice
   - `api/tracking.py`: `BinaryIO`
   - `costs/usage.py`: `Project`
   - `pipedag/steps.py`: `Trial`
   - `scale/batch.py`: `PartitionedDataset`
   - `worker.py`: `select`
   - `sdk-python/tests/test_resources.py`: unused `ack` and `sc`
10. **Migration chain.** Repro's `f7d2b4a6c8e1` and scale's `9c358a07e5db` changed parents. Check `alembic upgrade head` and `downgrade` on Postgres first.
11. **The new lock makes the pytest image heavy** (ray, pyspark, wandb, comet, datasets under --all-extras). Building it took hours under load. Consider leaving the scale-ray, spark, wandb and comet extras out of the test image.
12. **INT21b risks 1-4 and 8-13 still stand.**

## Final state

- HEAD of `feat/studio-v2-int21`: **d049b7c28**. That is the commit before this report; the report itself is committed on top.
- Alembic head: **`f7d2b4a6c8e1`** (94 revisions).
