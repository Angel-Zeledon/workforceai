# BF2 review (branch feat/studio-v2-bf2, 80b50061..ccbd5608)

Diff: review-bf2.diff (1304 lines, read in full). Merge with feat/studio-v2 conflicts only in `steps/compiler.py` (two hunks); everything else auto-merges.

### Spec Compliance
- Compliant on the core: auto imputer in every Studio pipeline, coded 422s on online predict, alias route, trial predict, batch (`error_details.code/params`), ONNX export strips the guard, old pickles load. Report claims verified.
- Cannot verify: behaviour after the compiler merge (see Issue 1) - the merge needs a rewrite, not a mechanical resolution.

### Tests run
- `test_auto_impute.py`: 16 passed (1 sklearn feature-names warning in the iforest test).
- `test_predict_schema.py` + `test_batch_predictions.py`: 22 passed (100 warnings, batch upload deprecation noise).
- Pickle compat: `test_pre_imputation_artifact_still_loads_and_nan_is_coded` passes. New class only appears in new pipelines (`pycaret.steps.auto_impute.AutoImputer`); old models score as before, only their errors are coded. OK.
- `batchPredict.helpers.test.ts`: fails identically on BOTH branch and feat/studio-v2 (`turns upload errors into plain language`, 500 now renders "...unexpected error... (kaboom)"). Classification: PRE-EXISTING on integration, not caused by BF2; belongs to the webfix/errors owner.

### Strengths
Guard fits on X only (target never used: no leakage; median/mode from training rows). Good typed errors, numeric strings accepted, `_to_numeric` never silently turns garbage into NaN. Legacy-model errors mapped via `classify_input_error`. ONNX round-trip test. Web `localizeCode` is small and tested.

### Issues
#### Important
1. **Composition with BF1 is unresolved and semantically doubles up.** Integration's compiler now builds `[bool_to_int, *steps, AutoFeaturePrep]`; BF2 builds `[_auto_impute_in, *steps, _auto_impute_out]`. The conflict must define an order (input guard, bool_to_int, steps, AutoFeaturePrep, and the output guard only if still needed). Concretely: (a) `AutoFeaturePrep` already maps missing/unseen categories and missing date parts to -1 and fills date parts, so the input guard filling categorical/date-string columns with the MODE first changes BF1's behaviour (a missing category becomes the most frequent level instead of "unknown"; a missing date string becomes the modal date) - the input guard should leave non-numeric columns to AutoFeaturePrep (keep numeric median + bool); (b) the output guard after AutoFeaturePrep is redundant for categoricals/dates; place it after the user steps only if a numeric step can emit NaN. Also the BF2 tests asserting `pipe.steps[0]`/step names (`test_compiled_pipeline_wraps_the_user_steps`, `test_user_imputation_step_keeps_its_strategy`) and the `auto_impute=False` "passthrough" shape must be re-derived on the merged compiler, and `test_auto_impute.py` plus `test_pipeline_compiler` re-run after merge.
2. **All-null column -> constant 0.0 contradicts BF1 and should be a drop.** BF1's `AutoFeaturePrep` drops all-null columns and records an `all_null_dropped` note (surfaced to the user). With BF2's input guard first, the column becomes a numeric constant 0.0, so BF1's drop/note never fires and a useless zero feature reaches every model (also a distance-based clustering feature). Make the guard skip EMPTY columns (leave them for AutoFeaturePrep; at predict time AutoFeaturePrep ignores it). Keep the 0.0 constant only where no AutoFeaturePrep exists (TS exogenous path, if that path really lacks it).
3. **Parallel error plumbing vs BF4.** `PredictSchemaError(code, message, **params)` has its own positional-code signature and `api/predict_errors.py` hand-builds five `ApiError`s with per-code messages/joined-string params, instead of BF4's `PyCaretError(message, code=..., **params)` + `errors.from_exception(422, exc)`. Not a second catalogue (strings live in the shared errors.json) but a second conversion path; it also won't be seen by BF4's `scan_coded_raises` (the code is positional, not `code=`). After merging BF4: raise `PredictSchemaError(msg, code="predict_...", columns=[...])` (subclass PyCaretError, ValueError), replace `predict_schema_api_error` by `from_exception(422, exc, "predict_input_invalid")` (web `interpolable` already joins arrays, so list params are fine; adjust the tests that assert joined strings), keep the batch `error_details` using `coded_params`. Add `PredictSchemaError` to `CODED_RAISES`. Likewise the web `localizeCode` should reuse any helper BF4's FailureNote adds rather than a second one.
4. **Silent dropping of extra columns is not documented anywhere user-facing** (no response field, no API docstring, no docs; `exports/kit.py:132` still tells users extra columns answer 422, which is the kit's own server but is now inconsistent with the hosted behaviour; batch jobs still reject extras unless `ignore_extra_columns`). Document it in the predict endpoint docstring/OpenAPI and release note (release note text exists in the report), and fix or qualify the kit README sentence. Preferable: return `ignored_columns` in the predict response.
5. **ONNX NaN behaviour undocumented.** Exported `.onnx` expects complete rows; onnxruntime will not raise on NaN for linear/tree graphs, it returns NaN/garbage silently. Only a docstring and release-note line mention it. Add a line to the bundle README / export response (`exports/bundle.py` header) stating inputs must be complete and imputed with the training medians (consider exporting the fill values in `input_schema.json`).

#### Minor
6. `compile_pipeline_spec` zero-step specs no longer ONNX-exportable (reported; acceptable, but add an `OnnxNotSupportedError` message that says why).
7. 3 failures in `test_error_codes` (`payment_provider_not_enabled`) and 2 lint errors are pre-existing on base, outside BF2.

### Assessment
**Task quality:** Needs fixes
**Reasoning:** Engine and API behaviour are sound and well tested standalone, but the auto-imputer double-handles categorical/date/all-null columns against BF1's AutoFeaturePrep, uses a parallel conversion path to BF4's coded errors, and the dropped-column / ONNX-NaN behaviours are undocumented. The vitest failure is pre-existing on feat/studio-v2.

CHANGES
1. Resolve the compiler conflict with an explicit order [AutoImputer-in, bool_to_int, steps, AutoFeaturePrep, (output guard only if needed)]; limit the input guard to numeric (median) and boolean columns, leaving categorical/date/text to AutoFeaturePrep (no mode-fill that overrides BF1's -1 unknown); re-run test_auto_impute, test_pipeline_compiler and fix tests that assert step names/shape.
2. Do not constant-fill all-null columns when AutoFeaturePrep is present; let BF1 drop them with its `all_null_dropped` note.
3. Use BF4's mechanism: `PredictSchemaError` built on `PyCaretError(code=..., **params)`, API via `from_exception(422, ...)`, register in `CODED_RAISES`; delete the hand-rolled `predict_schema_api_error`.
4. Document dropped extra columns (endpoint docstring/OpenAPI, ideally an `ignored_columns` response field) and fix the kit README "extra columns answer 422" line.
5. Document that ONNX exports have no imputer and expect complete rows (bundle README / export notes).

---
## Re-review (fix round 1: f222c72b, 73c12f3a, 46c3e90f)

Checks: `git merge-tree --write-tree feat/studio-v2 HEAD` is clean (tree 317f14ab, no conflicts). `test_auto_impute.py` 18 passed; `test_predict_schema.py` 6 passed (run alone, `--no-sync`).

1. Compiler order: verified in `compile_pipeline_spec`: input guard -> bool_to_int -> user steps -> output guard (only when user steps exist) -> AutoFeaturePrep. Guards fill numeric (median) and boolean (mode) columns only; categorical/date/text-string columns are SKIP and left to BF1's -1 mapping. FIXED.
2. All-null: dropped by BF1 (`all_null_dropped` note preserved) in compiled pipelines. `fill_empty=True` 0.0 is used only by the bare guard in `experiment.py` (forecasting regressors with no exogenous steps), which has no AutoFeaturePrep after it; when exogenous steps exist the compiled path drops the column. Justified. FIXED.
3. Coded errors: `PredictSchemaError(msg, code=..., **params)` on PyCaretError; API uses `from_exception(422, exc)`; `"PredictSchemaError": 0` in CODED_RAISES; `predict_errors.py` deleted with no remaining references; batch uses `coded_params`; duplicate web `localizeCode` removed (single FailureNote-style helper with fallback; batch helper adapted). FIXED.
4. `ignored_columns` in `PredictResponse`, both return paths, predict docstring and OpenAPI example text; kit README now says the hosted endpoint is more lenient. FIXED. Minor: it is computed after a successful predict only (fine) and the batch path still rejects extras unless `ignore_extra_columns` (documented already).
5. ONNX README note added in `bundle.py`. FIXED.

ONNX stripping of BoolToInt / pass-through AutoFeaturePrep: safe. Every bool/int/float column is declared a FloatTensorType in `render`, and the bundle's sample code feeds `astype(np.float32)`, so True/False arrive as 1.0/0.0, which is exactly what BoolToInt produced; no bools reach the graph. AutoFeaturePrep is removed only when its fitted `_plan` is all "keep"; a plan with any drop/cat/date action stays and the conversion fails with skl2onnx's own message (pre-existing BF1 limitation, now also for a pipeline that had a dropped all-null column; acceptable, reported as not convertible). Test `test_onnx_export_skips_the_auto_stages` covers the round trip.

Minor (not blocking): the bundle README does not literally say "send booleans as 0/1" (the sample code casts, so it works); add one line when convenient.

APPROVE
