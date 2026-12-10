# Task 29 re-review, fix round 1 (079c5d1c..02cad5c9)

Scope: merge 079c5d1c (remerge-diff), the fix diff, controller rulings. Re-ran `test_pipeline_specs_time_series_anomaly.py`: 24 passed (98 s). Web and engine tests not re-run (read only).

## Original findings

| # | Finding | Status | Evidence |
|---|---|---|---|
| MF1 | Time order silently lost (step uses date, NaT/dups, 0 or >1 candidates, undetected) | Addressed | `runs/time_series.py` `resolve_date_column` / `prepare_time_series_frame`: explicit or single candidate always sorted and indexed; NaT, unparseable and duplicate raise `TimeSeriesDataError`; step using the date raises; >1 candidate lists them. Called at execute (`pipeline_specs.py` `_check_time_series_data`, 422) and in the worker (`orchestrator._load_data`, trial error). Tests: shuffled sort, no-fallback cases, worker dup failure, 3 execute 422 cases. |
| MF2 | Anomaly plot unbounded | Addressed | `plots.py` `render_trial_plot`: fixed-seed sample (`_SAMPLE_SEED=0`, cap 20k, setting min 100), `rows_scored`/`rows_total`, per-trial cache. |
| I3 | Inline-data 404 shown as generic error | Addressed | Card shows API detail (web). |
| Minor: feature-names warning | Partial | Engine fix applies `estimator[:-1].transform(X)` before the bare detector (`plots/anomaly.py:47-51`), tested vs `decision_scores_` on a hand-built sklearn Pipeline. The same warning still prints in the API anomaly test run, so the real engine-built pipeline path is not shown fixed. The scorer swallows exceptions (`except Exception` then fallback), so a `-W error` run cannot prove it either. |
| Minor: fh int-only undocumented | Addressed | Docstring in `forecast_setup_params`. |
| Minor: failed anomaly run shows no message | Addressed | Card explains when no saved model. |

## Rulings check

- Date known (explicit or one candidate): always sorted; NaT/dups 422 at execute and trial failure at run time. Held.
- Steps referencing the date column: 422 at create/update/clone/execute when `date_column` is explicit (`check_time_series_steps`). With an auto-detected date column it is only caught at execute and at run time, not on create/update/validate. Acceptable under "compile time = execute", but see Minor 2.
- No date column: allowed, `RangeIndex` in file order, `attrs["time_index"]="row_order"`, recorded as `setup_params._time_index` on the snapshot (test asserts), UI notice (`NO_DATE_NOTICE`, `RunResults.tsx:320`). Held.
- >1 candidate, no explicit: 422 listing candidates; held, tested.
- Anomaly plot: fixed seed, 20k cap, per-trial cache, preprocessing applied (see partial above). Held.

## Merge 079c5d1c

Remerge conflicts are all resolved keeping both sides: StepCard (T33 `requires_extra`/`available` plus T29 `time_series_scopes`, in `cards.py`, `steps/base.py`, `types.ts`), `model_selection.py` (T30 `_TUNING_METHODS` with optuna and `_TUNING_KEYS`, plus forecast keys), `pipeline_specs.py` (T27 `require_spec_role`; `_live_spec(..., "editor")` on execute/update/clone; validate and get use "viewer"; the old TS rejection at execute is removed). T30 optuna paths in `orchestrator.py` intact. No new routes; no unguarded handler.

## Regression checks

- Cache key: `plot-cache/<trial.id>/<kind>-<sha256[:16]>-<cap>.json`. Retraining the same trial id (`ensembles.py:601`, `orchestrator.py:1101`) rewrites `sha256`, so the key changes: no stale figure. Stale files for old hashes are never deleted (Minor 3).
- Path traversal: `kind` is validated against `_PLOT_REGISTRY` before use; `trial.id` is a server UUID; no user string reaches the path. Access is checked (`_trial_access`, viewer) before the cache read. Safe.
- Concurrency: the temp file name is shared (`cache.with_suffix(".tmp")`). Two simultaneous misses can interleave writes; `replace` may move a partial file, which the reader handles (`ValueError` then recompute) and a failed `replace` is caught. No wrong data served, only wasted work (Minor 1).
- Exogenous alignment: the date is dropped and the whole frame is sorted by index, so target and exogenous columns move together. `_pipeline_spec_columns` is taken from the prepared frame. OK.
- Other tasks: `prepare_time_series_frame` is only on the TS branch; the plot cap only for `task == "anomaly"`; `_scores_and_labels` change only affects Pipelines with more than one step (clustering shares the helper only if routed through `plots/anomaly.py`; not touched). `_time_index`/`_date_column` are popped in `_build_experiment`, which all follow-on paths use (`ensembles.py:563`, `orchestrator.py:371/463`).

## New issues

### Critical
None.

### Important
None.

### Minor
1. `plots.py:~325` shared `.tmp` name for concurrent writers; use a unique temp (uuid or pid) per write. Harmless today.
2. `pipeline_specs.py` `check_time_series_steps`: with an auto-detected date column, a step using it is not rejected on create/update/validate (only on execute and in the worker). Consider using the dataset's column dtypes when known.
3. `plots.py:339` cache files are never pruned (old sha, old cap, deleted trials/runs).
4. `pipeline_specs.py` `_execute_frame` parses the whole CSV in the request thread (and again in the worker). Fine for now; large files will slow execute.
5. Feature-names warning: add an engine-level test using a real `AnomalyExperiment`-built pipeline, or confirm the warning source; the unit test does not exercise it.
6. An explicit numeric date column (e.g. year as int) is parsed by `pd.to_datetime` as epoch nanoseconds. It sorts correctly but silently loses a regular frequency; consider a note.

## Assessment

**Approved.** No must-fix items. Suggested follow-ups: Minor 1, 2 and 5.
