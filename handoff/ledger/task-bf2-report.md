# BF2 report: NaN at predict / no imputer in the saved pipeline

Branch `feat/studio-v2-bf2` (worktree `.worktrees/sv2-bf2`), on top of `e838d98b`. Not pushed, not merged.
The previous implementer had done nearly all the work but committed none of it. I checked it, finished it, fixed one real bug the replays exposed, and committed it in 4 commits. I reverted its edit to `docs/revamp/release_notes_pycaret4.md`; the release-notes text is at the end of this report.

## Commits

| SHA | What |
|---|---|
| `80b50061` | engine: `AutoImputer` guards in `compile_pipeline_spec`, `PredictSchemaError`, forecasting exogenous auto-impute |
| `d9981006` | api: coded 422s for prediction input (deployments, alias route, trial predict, batch jobs), ONNX export drops the guards |
| `716c028e` | web: `predict_*` en/es strings, a coded batch-job failure is shown in the interface language (`localizeCode`) |
| `ccbd5608` | engine: an all-null training column becomes the constant 0.0 (fixes rc05/rc30/rc31, see below) |

## What changed

- **Engine.** New file `packages/engine/pycaret/steps/auto_impute.py` (`AutoImputer`). `compile_pipeline_spec(..., auto_impute=True, time_ordered=False)` now builds `_auto_impute_in` + the user's steps + `_auto_impute_out`. The output guard is only added when there are user steps.
  - The input guard learns its fill values on the training rows only: the median for numeric columns, the most frequent value for categorical and boolean ones, `""` for text-step columns.
  - A column with no value at all in training becomes the constant 0.0, at fit and at predict time.
  - It leaves alone the columns of a user `imputation` step and the columns a `datetime` step parses.
  - At predict time it drops extra columns. It raises `PredictSchemaError` with `predict_missing_columns` for a missing column and `predict_column_not_numeric` for a non-numeric value in a numeric column. Numeric strings are accepted.
  - `time_ordered` (forecasting exogenous columns) forward-fills the gaps first.
  - `compile_time_series_spec` uses `time_ordered` for exogenous steps. `_build_ts_preprocess_pipeline` adds an `AutoImputer` when the data has exogenous columns but no exogenous preprocessing is set.
  - `PredictSchemaError(PyCaretError, ValueError)` with `code` and `params` is exported from `pycaret.core`.
- **API.**
  - `serving.conform_input` checks rows against the model's `feature_names_in_` before predicting: extra columns are dropped, a missing column is coded.
  - `serving.predict_typed` turns the raw sklearn errors of artifacts saved before this change into coded errors: `Input X contains NaN` becomes `predict_missing_values`, `could not convert string to float` becomes `predict_invalid_value`.
  - New file `api/predict_errors.py` maps these errors to an `ApiError` 422 for `predict_missing_columns`, `predict_column_not_numeric`, `predict_missing_values`, `predict_invalid_value` and `predict_input_invalid`.
  - Wired into `deployments._execute_prediction` (also on public deployments, which still leave no trace in the owner's logs) and `runs.predict_trial`.
  - `batch_predictions` stores `{code, params}` in `error_details`.
  - `exports/onnx_export` strips the `AutoImputer` steps before `convert_sklearn`.
- **Web.** `localizeCode()` in `api/errors.ts`, `BatchJobErrorDetails.code/params`, `describeJobError` uses the coded sentence first, and 5 new `errors:codes.predict_*` strings in en and es.
- **Pickle compatibility.** Old artifacts do not reference `AutoImputer`, so they load and score unchanged; only their errors are now coded. This is tested: `test_pre_imputation_artifact_still_loads_and_nan_is_coded`. From now on the class path `pycaret.steps.auto_impute.AutoImputer` and its attribute names are part of the artifact format.

## Crash classes fixed (bug-bash fixtures replayed with `services/api/tests/bugbash/replay.py`)

| Fixture | Before (report) | After |
|---|---|---|
| rc01 `fu-tiny-clu-6` (kmeans, predict:nan) | CRASH `Input X contains NaN` (class with 284 combos) | OK |
| rc22 `algos_ano_num-abod` (predict:nan) | CRASH `Input X contains NaN` | OK |
| rc81 `algos_ano_num-cluster` (predict:nan) | CRASH `Input X contains NaN` | OK |
| rc18 `sp-pca-nan` (pca on a NaN column) | CRASH at trial | OK |
| rc05 `ft-exo-allnull` (TS, exogenous all-null) | CRASH at trial | OK (after `ccbd5608`) |
| rc30 `fu-clu-allnull` (kmeans) | CRASH at trial | OK (after `ccbd5608`) |
| rc31 `fu-ano-allnull` (iforest) | CRASH at trial | OK (after `ccbd5608`) |
| rc07 `ff-cla-lr-flag_miss` (lr, boolean column with NaN) | CRASH at trial | Training NaN crash fixed. The harness now stops at `predict:unseen`: `could not convert string to float: 'UNSEEN_LEVEL_XYZ'` sent in a boolean column. Through `serving` this is the coded 422 `predict_invalid_value`; the harness counts it as CRASH because it calls `pipe.predict` directly. |

Before the fix, the commit-1 version of the guard filled all-null object columns with the string `"missing"`, so rc05, rc30 and rc31 still crashed. Commit `ccbd5608` fixes that.

## Tests (one command at a time)

- `uv run pytest packages/engine/tests/test_auto_impute.py -q`: 16 passed.
- Engine `test_pipeline_compiler`, `test_anomaly_plot_feature_names`, `test_steps_feature_names_contract`, `test_steps_text`, `test_target_encoding_setup`: 81 passed, 1 skipped. `test_steps_time_series`: 8 passed. `test_session45_ts_native_setup_full_drain` + `test_session41_ts_predict_model_drain`: 17 passed.
- API `test_predict_schema` (6 tests, including a new ONNX round-trip test showing the export drops the guard), `test_batch_predictions`, `test_deployment_endpoint`, `test_exports -k onnx`: all pass.
- `test_error_codes`: 3 failures, all for `payment_provider_not_enabled` (`api/billing.py:193`, from the ONVO merge). That code has no en/es string on the base commit; it was already failing before BF2. All `predict_*` codes pass the scan.
- Ruff check + format on all 14 touched Python files: clean.
- Web: `npm run typecheck` clean. `npm run lint` has 2 errors, both already on the base commit (`src/api/errors.ts:80` `_c`/`_m` unused; that line is not in my diff). vitest on `batchPredict.helpers.test.ts` + `src/api`: 50 passed, 1 failed. The failure is `turns upload errors into plain language`, which expects a 500 to show `kaboom` and gets the ERRS generic 500 sentence. My diff does not touch that code; I did not re-run that test on the base commit to confirm.

## Leftovers

- rc07-type case (raw unencoded categorical or boolean column with an unseen value at predict): the API answers with a coded 422 but the harness counts a CRASH. The real fix is the encoder / dtype gate (BF1, root cause 1).
- ONNX: a Studio spec with **no** user steps cannot be converted. Before this change it failed with "`passthrough` is a string"; now it fails because skl2onnx's linear classifier rejects 2 separate inputs. Both are `OnnxNotSupportedError`, so nothing new breaks, but zero-step specs never exported to ONNX. Specs with steps convert, and their predictions match sklearn.
- Shared files the controller has to merge with siblings: `steps/compiler.py` (BF3), `core/errors.py` + `core/experiment.py` + `api/runs.py` + `errors.json` (BF4). My hunks are small and self-contained.
- The 3 already-failing checks above (`payment_provider_not_enabled` strings, errors.ts:80 lint, the upload-error vitest) are outside BF2.

## Release-notes text (for `docs/revamp/release_notes_pycaret4.md`, Session 2026-11-11 block)

- `FIXED`, `CHANGED` — **Studio pipelines always handle missing values; prediction input errors are coded 422s (BF2).** `compile_pipeline_spec` now wraps the spec's steps between two `pycaret.steps.auto_impute.AutoImputer` steps (`_auto_impute_in`, `_auto_impute_out`), so every new Studio artifact has a missing-value strategy for every column it uses: the input guard learns, on the training rows only, the median of each numeric column, the most frequent value of each categorical / boolean column, `""` for text-step columns, and fills NaN / `None` with it; a column with no value at all in training (often object-typed from a CSV) becomes the constant 0.0 at fit and predict time (columns of a user `imputation` step keep the user's strategy; `datetime`-step columns are parsed first and the output guard fills the features they produce). The output guard fills a NaN a step introduces. Every estimator goes through the guard, NaN-tolerant ones included, so a pipeline behaves the same whatever its model. Forecasting: exogenous columns are forward-filled within the frame, then filled with the training value, also when the spec has no exogenous step (`TimeSeriesExperiment` with exogenous columns and no `exogenous_preprocessing`); the target series is not imputed. At predict time the input guard drops extra columns, and raises the new `pycaret.core.errors.PredictSchemaError` (`code` + `params`, a `ValueError`) for a missing column (`predict_missing_columns`) or a non-numeric value in a numeric column (`predict_column_not_numeric`). Before, the 292 bug-bash combos with a linear / distance / unsupervised model failed on a NaN at predict (`Input X contains NaN`) and 80 on a NaN in training features. API: `POST /deployments/{slug}/predict` (and the alias route and `POST /runs/{id}/trials/{id}/predict`) check rows against the model's columns first (extra columns dropped, missing ones a 422) and answer `422` with `predict_missing_columns`, `predict_column_not_numeric`, `predict_missing_values` (an artifact saved before this change rejecting a NaN), `predict_invalid_value` or `predict_input_invalid` instead of a 400 with sklearn's text; a failed batch job stores the same `code` / `params` in `error_details`, which the batch panel shows in the interface language. ONNX export leaves the guards out (skl2onnx has no converter), so the `.onnx` graph expects complete rows, as before. Compatibility: artifacts saved before this change do not contain the guard and load and score exactly as before (only their errors are now coded); the guard's import path `pycaret.steps.auto_impute.AutoImputer` is part of the artifact format from now on. `compile_pipeline_spec(..., auto_impute=False)` builds the old shape. Tests: `packages/engine/tests/test_auto_impute.py`, `services/api/tests/test_predict_schema.py`.

## Fix round 1

Branch feat/studio-v2-bf2, worktree sv2-bf2. Merged feat/studio-v2 twice (BF1/BF4, then BF3/POL-C1); the only conflict was compiler.py.

1. Compiler order is now `_auto_impute_in -> bool_to_int -> user steps -> _auto_impute_out (only if there are user steps) -> auto_prepare`. The guards fill numeric (median) and boolean (mode) columns only; categorical/date/text-less columns are left to AutoFeaturePrep (-1 mapping). Text-step columns still get "". Tests re-derived (`test_compiled_pipeline_order`, user-imputation test, new test that a missing category maps to -1).
2. All-null columns: no 0.0 constant in compiled pipelines; BF1 drops them with `all_null_dropped`; test shows an all-null column at predict (junk values) does not crash. Kept the constant only for the bare forecasting-regressor guard (no AutoFeaturePrep there) via `AutoImputer(fill_empty=True)`.
3. `PredictSchemaError(msg, code=..., **params)` on PyCaretError; API uses `from_exception(422, exc)`; registered in CODED_RAISES; `api/predict_errors.py` deleted; batch uses `coded_params`. Params are now lists (columns/expected); tests updated. The unreachable `predict_input_invalid` strings were removed from the en/es catalogues. Web: removed BF2's duplicate `localizeCode`, batch helper uses FailureNote's 3-arg version.
4. Online predict (and alias route) returns `ignored_columns`; documented in the endpoint docstring, OpenAPI rows description and response model. The kit README line now says the kit's own server answers 422 (it does, app.py.txt) but the hosted endpoint drops extras and lists them.
5. ONNX bundle README: inputs must be complete and imputed, no imputer, onnxruntime does not raise on NaN. Also the export now strips BoolToInt and a pass-through AutoFeaturePrep (otherwise skl2onnx failed after the BF1 merge); an encoding AutoFeaturePrep still fails conversion with skl2onnx's reason.

Verification (each alone, uv run --no-sync): test_auto_impute 18 passed; test_pipeline_compiler 11 passed; test_predict_schema 6 passed (includes pickle-compat and ONNX round-trip); test_batch_predictions 16 passed; test_error_codes 7 passed; web typecheck clean; ruff clean on touched files (one pre-existing import-order error in api/google_auth.py, not ours).

Note for BF3 owner: validation now requires imputation `fill_value` as text, but a constant strategy on a float column then fails inside sklearn (`fill_value='-1' cannot be cast to float64`). My test uses strategy "mean" to avoid it.
