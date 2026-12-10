# Task 30 review: Bayesian / Optuna tuning (3da21ae8..aef1cbc7)

Tests run: engine `test_task30_optuna_tune.py` 5 passed; API `test_task30_optuna_tuning.py` 10 passed; web `AlgorithmTuning.test.tsx` 5 passed and `TrialDetail.tuneHistory.test.tsx` 3 passed.
uv.lock diff checked: only adds `optuna` 5.0.0, `colorlog` 6.12.0 (colorama win32 marker), the `tuning` extra edges, and `provides-extras`. No unrelated bumps.

## Spec Compliance

- "optuna" (TPE) choice via optional `tuning` extra: met. Engine `tuning = ["optuna>=4.0; python_version >= '3.11'"]`, also in `full`; server `tuning = ["pycaret[tuning]"]`. Lazy import, so no hard dependency. Lock is minimal.
- n_trials / timeout with server-mirrored limits: met. `tuning_limits.py` (1-200 / 10-3600 s, defaults 20 / 600) is mirrored in web constants, and the mirror is asserted in a web test. "?" tooltips on both fields quote the range and default.
- History persisted on the trial and charted: met. `_cv_history` (+ `state`) and `_tuning` are stored; TrialDetail plots only stored data and shows an empty state with no chart when absent. Failed trials are not plotted and the count is shown.
- Baseline never tuned: met on both layers. Dispatch skips `tuning` for `is_baseline` and the orchestrator re-checks `payload.get("is_baseline")`. The API test asserts the baseline job has no tuning and the trial has no `_tuning` / `_cv_history`, even with a user "dummy" trial sharing the model_id.
- `model_tuning` stripped in `_COMPARE_ONLY_KEYS`: pre-existing, unchanged; `normalise_tuning` is the only producer and drops foreign keys (tested).
- Tests skip without optuna: engine via module-level `importorskip`; API run test via `importorskip`. The validation/422 tests monkeypatch `optuna_available`, so they run everywhere. Good.
- ADR and release note: both appended in the right place; the ADR is accurate (matches the lock).

## Strengths

- Ask-and-tell plus sklearn `cross_validate` means the CV loop, folds (`fold_generator` or the `fold` arg), scorer string and sign convention are the same objects used by random/grid. No hand-rolled CV.
- Seeded `TPESampler(seed=session_id)`, sequential ask/tell, so it is reproducible for a fixed session_id.
- Failed or non-finite candidates are recorded as FAIL and can never be chosen; if none succeed it raises a clear error. `fixed_params` are removed from the space (shared code path after the space is built), and an empty space falls back to the plain fit, so `search is None` still means "not tuned".
- Best params are refit on the full training data. Timeout semantic is explicit: the first trial always runs, and it is checked before each later trial. `stopped_by_timeout` and `trials_run` are reported and shown.
- Server validation is complete (type, bounds, bool rejected, unknown keys rejected). The 422 for a missing extra names `pycaret-server[tuning]`. `describe/models/{id}` advertises `tuning_methods` so the UI disables the option with a reason. Every spec/template/retraining/LLM-suggestion path funnels through `validate_model_selection`.
- History size is bounded: `_shrink_cv_history` caps at 200 entries (= max trials), NaN/inf mapped to null (valid JSON).
- Web: lucide/existing InfoTooltip, English copy, dark classes on new text, Algorithms-step edits stay local to `AlgorithmTuning` (low T29 conflict risk). Also fixed a latent bug: `update({ ...tuning, method, ... })` no longer drops `n_trials`/`timeout` when editing folds.
- T17 test change (item 5) is a legitimate adaptation: since T20 every run also has a baseline "dummy" trial, so `.one()` on all run trials would raise `MultipleResultsFound`. The fix filters `is_baseline.is_(False)` and keeps every original assertion (`succeeded`, no `_tuning`, `_tuning_skipped`). Nothing was weakened.

## Issues

### Critical
None.

### Important
1. `packages/engine/pycaret/core/optuna_search.py` (`run_optuna_search`): the timeout is only checked between trials. One trial = a full k-fold CV of whatever the sampler picked (e.g. a large forest or MLP), so a 10 s timeout can overrun by minutes, and the 3600 s cap is not a hard wall-clock bound for the worker. The tooltip is honest about it ("the one in progress finishes"), so this is acceptable for v1, but it should be listed as a known limitation in the report/ADR. Optional fix: pass a stop callback or use `cross_validate` with a per-trial budget; at minimum document it.
2. `services/api/pycaret_server/runs/orchestrator.py` (~line 979): availability is validated only when a spec/template is saved. A spec saved on a server that had optuna and later executed on one without (separate worker image, e.g. redis backend with a different install) fails the trial with an ImportError message from the worker rather than the 422 contract. Fix: re-check `optuna_available()` in the dispatch/run-create path, or make the trial error text map the ImportError to the same message. (Edge case, not a spec violation.)

### Minor
1. `optuna_search.py` `optuna.logging.set_verbosity(optuna.logging.WARNING)` mutates optuna's process-global logger on every search (leaks into any other optuna user in the server process). Fix: scope it (save and restore the previous level in try/finally).
2. `optuna_search.py` error behaviour differs from random/grid (`error_score=0.0` there; here NaN, then FAIL). This is better (a failed candidate cannot win on negative-scored metrics), but undocumented; mention it in the `tune_model` docstring.
3. Test gaps in `test_task30_optuna_tune.py`: no test of the failed-candidate path (`state == "fail"`, never best), no test for reproducibility under the same `session_id` (the main seeding claim), no end-to-end check that a log/categorical space actually samples inside bounds, no test that scoring/folds equal the random path. The space-conversion test covers int/float-log/categorical conversion only.
4. `apps/web/src/pages/TrialDetail.tsx` plot layout hardcodes light-theme colours (`gridcolor #e4e4e7`, font `#52525b`); in dark mode the grid and tick text are low-contrast. Pre-existing for random search, but this task makes the chart a headline feature. Fix: pick colours from `useTheme`/CSS vars.
5. `AlgorithmTuning.tsx`: if a saved spec already has `method: 'optuna'` and the server lacks optuna, the Bayesian radio shows selected but disabled with no inline warning (only the `title`). Consider an inline notice. 375 px layout of the extra Trials/Timeout controls was not visually verified by me (the row appears to wrap via flex; no screenshot test).
6. `engine pyproject`: the `python_version >= '3.11'` marker is cosmetic if `requires-python` is already >=3.11; harmless, but the ADR claim that it affects resolution is slightly overstated.
7. `TrialDetail.tsx` `(kind === 'tuned' || params._tuning != null)`: fine; just note `TuneHistorySection` is now exported solely for the test.

## Assessment

**Approved** (no blocking defects; Important items are documentation / hardening and may be tracked as follow-ups).

## Must-fix list

None required. Recommended before merge (cheap): (a) restore optuna's logging verbosity after the search (Minor 1); (b) add one reproducibility test and one failed-trial test (Minor 3); (c) note the soft-timeout limitation in the ADR (Important 1).
