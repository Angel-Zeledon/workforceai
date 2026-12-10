# task-onnx report

Branch feat/studio-v2-onnx, final commit 073aba10 (merged feat/studio-v2-recfix and feat/studio-v2-int6; where
the int6 skl2onnx converter for AutoScaler/NonNegativeShift conflicted, the new compiler replaces it;
test_recipes_onnx.py passes).

## What changed

- `services/api/pycaret_server/exports/onnx_graph.py` (new): compiler from the FITTED pipeline to ONNX, stage by
  stage, with an explicit table column name -> tensor (no name propagation through skl2onnx).
- `onnx_dates.py` (new): ISO-8601 date parts (year, month, day, dayofweek, hour, quarter) with string ops.
- `onnx_errors.py` (new): `OnnxNotSupportedError(code, params)` + the refusals.
- `onnx_export.py`: render/support; only the final estimator goes through skl2onnx; classifiers return the ORIGINAL
  labels; self-check of every export on the run's own rows (real rows, same rows with gaps, same rows with unseen
  categories) against `pipeline.predict` / `predict_proba`: probabilities within 1e-4, identical labels, regression
  within 1e-4 relative; a mismatch is refused (`onnx_not_verified`), nothing is loosened.
- `GET /runs/{r}/trials/{t}/export/onnx/support` (cheap, converts nothing): `{supported, code, params}`.
- Web: download menu (row menus, run header) and Download tab ask first and disable ONNX with the reason (en+es);
  new hook `useOnnxSupport`, `OverflowMenu.onOpenChange`.
- Error codes (en+es in `errors.json`): onnx_step_unsupported, onnx_model_unsupported, onnx_task_unsupported,
  onnx_schema_unavailable, onnx_not_verified, onnx_dependency_missing. Bundle README rewritten.

## Input contract (changed)

One input per original column, shape [N,1]: numbers are **double** (was float32: float32 rounding of the inputs
alone changed tree predictions on ~8% of rows of the product-demand case, so float64 is the only faithful input),
text is string, bool is double 0/1. Input names are the column names. Missing number = NaN, missing text = empty
string (tokens nan/NaN/None/<NA>/NaT also read as missing unless the pipeline knows them as a category). Dates are
ISO-8601 text (`YYYY-MM-DD[ T]HH:MM[:SS]`). Tests feeding float32 were updated to feed the session's type.

## What converts (verified with onnxruntime against the pipeline, incl. gaps and unseen categories)

- Steps: drop, rename, change dtype (float/int), imputation (mean/median/most_frequent/constant) and the automatic
  input/output guards, one-hot, ordinal, label, frequency, target, binary encoding, standard / min-max / robust /
  max-abs scalers, normalizer, power transformer (yeo-johnson, box-cox), log, winsorization, outlier clipping, date
  extraction, cyclical, PCA, low-variance, correlation removal, feature selection, automatic scaling, automatic
  non-negative shift, automatic date/category/boolean preparation, the non-Studio ColumnTransformer path.
- Models: logistic/linear/ridge/lasso/SGD/LinearSVC/ridge classifier, SVC, random forest, extra trees, decision tree,
  gradient boosting, AdaBoost, KNN, MLP, Gaussian NB (classifiers and regressors), 111 parametrised cases.
- The 5 supervised ready-made cases (churn, credit, leads, price, demand; models lr/rf/gbc/gbr) trained on the
  full CSVs through the API: all trials export (200) and match.

## What does not convert, and what the user sees

The route answers a coded 422 (`code`, `params`, English `detail`; the UI string is bilingual and names the step or
model and says "Download the model as a Python file or use the API instead"), and the menu disables ONNX up front
with the same reason:

- XGBoost, LightGBM, CatBoost (`onnx_model_unsupported`): no converter without onnxmltools (not a dependency);
  I did not hand-write tree converters.
- HistGradientBoosting (`onnx_model_unsupported`): the installed skl2onnx 1.20 / onnx 1.22 cannot build its node.
- Quantile transformer, text steps (TF-IDF, bag of words, SVD, sentence embeddings), unknown custom steps
  (`onnx_step_unsupported`, step name shown). Binning does not exist as an engine step.
- Clustering, anomaly, time series (`onnx_task_unsupported`); ensembles (voting/stacking/blend, whose members carry
  their own pipelines) are refused by the converter (`onnx_model_unsupported`); LinearDiscriminantAnalysis is
  excluded from the claims: its skl2onnx graph disagreed with the pipeline by 0.15 in probability, so the self-check
  refuses it (`onnx_not_verified`).
- Anything whose graph differs from the pipeline on the run's rows (`onnx_not_verified`).
- Dates in other formats than ISO-8601 read as missing in the graph.

## Findings worth knowing

- scikit-learn encoders treat None and NaN differently (a None in a text column is an unknown category, not a
  gap; SimpleImputer does not fill it). Data posted inline as JSON (None) therefore behaves differently from an
  uploaded CSV (NaN) in the pipeline itself. ONNX follows NaN/empty-string semantics (None category is read as the
  missing category); the self-check injects gaps in the representation the data had.
- onnxruntime 1.28 has no float64 Cos kernel (cos is emitted as sin(x+pi/2)) and rejects ZipMap on double
  probabilities; the exporter falls back to float32 features when onnxruntime rejects the float64 graph.

## Verification (VPS, final commit 073aba10)

- test_onnx_pipelines.py 111 passed; test_exports.py 17 passed, 1 skipped; test_error_codes.py 7 passed;
  test_recipes_onnx.py 2 passed; test_predict_schema.py 6 passed; test_label_predictions.py 1 passed;
  test_deploy_kits.py 11 passed, 1 skipped, 1 failed: `test_kit_denied_to_non_members` expects the body
  `{"detail": "run not found"}` but the API now also sends code/params; unrelated to ONNX, not touched.
- Web (vpsci): tsc 0, eslint 0, vitest 5 files / 77 tests passed (DeployExportPanel, RunResults, deploy.i18n,
  RunDetail, OverflowMenu).
- ruff check/format clean on touched Python files (uvx ruff).

## Not verified

- Models not in the list above (calibrated, tuned wrappers, custom estimators) and non-ISO dates beyond the
  rule above; the unit tests use synthetic data plus the 5 use cases, not user data.
- Menu behaviour in a real browser (only vitest); the support route loads the model file per request.
- Comparison above 200 sampled rows x 3 variants per export; very rare tree-split ties at float32 could still
  show up and would be refused by the self-check rather than shipped.
