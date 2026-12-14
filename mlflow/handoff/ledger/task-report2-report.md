# Task report2: plain-language model report (forecast, anomaly, clustering)

Worktree sv2-report2, branch feat/studio-v2-report2. Nothing pushed.

## Done
1. No internal words: display names (names.py: algorithm catalogue names, step names as the UI Columns step, origin in plain words). UUIDs only in a small "Datos tecnicos / Technical data" block at the end. "Columna objetivo: -" omitted. "Origen" -> "Como se creo / How it was made".
2. Forecast: what/frequency/dates/horizon/tested window; error in one sentence (MAE + MAPE); comparison with naive / seasonal naive trials of the same run (better / same / worse, honest); MASE one clause; interval coverage from stored COVERAGE; chart (history, real, forecast of the test window, drawn with the PDF canvas); few-rows rule = fewer than 3 seasons.
3. Anomaly: what counts as unusual, count and %, score cut, standout columns, up to 3 example rows (numeric input columns only, id/personal-looking names blocked), explicit "no accuracy, no known answers", what to do.
4. Clustering: number of groups, size bars, top-3 traits per group vs average (numeric and categorical), silhouette only if stored.
5. Classification/regression: other measures (AUC, recall, F1, ...) now explained in words; unknown measures omitted.
6. Layout: model card kept together (ensure_room), tighter re-layout when the last page is under 30% full, "not included" is one small line.
Unsupervised figures come from the fitted model and the stored data (sampled at 50,000 rows); no silhouette is computed.

## Tests (VPS, final commit)
test_model_report.py 18 passed; test_error_codes.py 7 passed.

## Not verified
No PDF rasterizer: nothing was looked at visually (text and structure checked only; chart geometry unseen). Forecast facts (sktime predict path) are not covered by an end-to-end test, only by fact-level tests; the real forecast/anomaly/clustering runs on the VPS use cases were not regenerated.
