# Security review: autofe (sv2-autofe, e2664b52..ee78686c vs main)

Scope: `git diff main...HEAD -- services packages apps/web/src`.

## Code execution
- No eval/exec/pickle/subprocess/import-by-name in the diff. Generated features are registry steps (date_features, numeric_combination, group_statistics, missing_indicator, text_statistics, plus existing frequency_encoding). Ops/parts/stats are validated against fixed tuples (`autofe.py` PAIR_OPS, DATE_PARTS, CYCLES, GROUP_STATS via `validate_params`). Column names are only used as dict keys / f-string names, never evaluated.
- Candidate steps returned by `keep` come from the server-stored job result, not from the client; client `existing_steps` goes through `simulate_schema` (registry whitelist, StepValidationError -> 422). OK.
- Candidate list is not client-injectable: `keep` rejects ids not in the job result (404).

## ONNX handlers
- `onnx_graph.py` handlers dispatch on exact transformer class identity (`t is afe._X`), build fixed ONNX op nodes, and refuse unsupported cases (`days_since_latest`, non-str date col, non-numeric group value) via `refuse_step`. Lookup tables are embedded as constants. No file/path/eval use. Safe. Note: group_statistics embeds category->mean values of the tenant's own training data in the model, same exposure as other encoders.

## Caps
- Request clamped: sample_rows (>=100, <= 100k), max_candidates (<=30/60), time budget (5..600s, further min with plan max_trial_seconds), max_cells 4M, max_columns 200, min rows 100. One active job per workspace (409), per-user rate limit 10/600s, `plans.check_trial_dispatch`, demo blocked, SQL sources need SQL role. Executor max_workers=2.
- Time budget is cooperative: checked between candidates only; `checkpoint()` between folds. Baseline and the first candidate are not time-bounded (SHOULD-1).

## Authz
- start: editor + own data source in workspace (`own_data_source_id`); get/list: viewer; cancel/keep: editor; job->project role check on every job route; list scoped by workspace and project. Results contain column names, scores and explanations, no raw rows. OK.

## SHOULD (not blocking)
1. `autofe/service.py` `handle_job`/`load_frame`: `read_full` loads the whole dataset into the API/worker process before the max_cells/sample cap in `autofe_search.py:~185`, and the search runs in an in-process thread that cannot be killed; HistGradientBoosting uses all cores. A very large source can spike memory/CPU for other tenants. Prefer a row-limited read or run in the worker only.
2. `autofe_search.py` ~560-640: add a hard deadline around baseline/first candidate (checkpoint inside fold loop already exists; compare against deadline too).
3. `service.start_search` check-then-insert on `active_job` is racy (two concurrent POSTs can both pass); add a unique/advisory guard.
4. `service.handle_job` stores `str(exc)[:500]` in the job payload shown to viewers; low risk, may echo values from data.

## MUST items
None.

VERDICT: SHIP
