# POL-A1 report: Analyses and Notebooks

Worktree `.worktrees/sv2-pola1`, branch `feat/studio-v2-pola1`. Nothing pushed or merged.

## Items

| ID | Status | What changed |
|---|---|---|
| A1-1 | fixed | Save invalidates `['analyses','for-project',projectId]` and shows `errorMessage(saveMutation.error)`. |
| A1-2 | fixed | Preview and Run errors go through `errorMessage`. The list, detail and results queries each have a `RetryErrorCard` (new `components/ui/RetryErrorCard.tsx`, localised, with a Retry button). |
| A1-3 | fixed | The source picker uses an allow-list of tabular kinds (csv/excel/parquet and the SQL kinds), not just `csv_upload`. When none exist, a helper line explains it. Preview and Save show the reason they are disabled. |
| A1-4 | fixed | Parameters are `<select>`s (and checkbox lists for predictors and covariates) filled from `dataSourcesApi.profile()`. Required fields are validated client-side, and optional empty fields are never sent. ARIMA order and horizon are validated. If the profile fails to load, the form falls back to text inputs with a note. |
| A1-5 | fixed | The server adds `interpretation_code` + `interpretation_params`, and keeps the English `interpretation`. The web renders `analyses.interpretation.*` (en+es) with locale-formatted numbers, and also maps effect-size names and table headers. |
| A1-6 | fixed | Result header has an OverflowMenu (rename dialog, delete with confirm). Save, Run, Preview, rename and delete are gated by `useProjectAccess`, and viewers get a note. The mode lives in the URL (`?mode=new&kind=…`, `?mode=result&id=…`). |
| A1-7 | fixed | Notebooks: list error card with retry; Open and create errors are shown. |
| A1-8 | fixed | Closing the session dialog stops the session. There is also a "Stop session" button, and a 30 s heartbeat while the dialog is open. A failed stop is reported. |
| A1-9 | fixed | "New notebook", "Open" and delete are hidden for viewers. Delete has a confirm dialog via OverflowMenu. |
| A1-10 | fixed | No wrong-kind flash (shows an empty marker until loaded). Totals go through `formatInteger`. |
| A1-11 | fixed | `backendUnavailableBody` is now product language. The admin detail (`PYCARET_NOTEBOOK_BACKEND`) is behind a `<details>` disclosure. |

Also fixed: the t-test interpretation was blanked by an operator-precedence slip in `procedures.py`. The English prose now always includes the mean difference.

## Server error codes (snake_case, with params)

Raised via `AnalysisProcedureError(code, message, **params)` and returned as 400 `{detail, code, params}` through the existing ApiError path. Both `en` and `es` strings are in `errors.json`.

- `analysis_column_not_found` (column)
- `analysis_column_not_numeric` (column)
- `analysis_two_levels_required` (count)
- `analysis_groups_required` (count)
- `analysis_predictors_required`
- `analysis_prophet_missing`
- `analysis_unknown_kind` (kind)

`run-once` now also returns the coded `analysis_failed_name_exc` 500, as `run` already did. `tests/_error_codes.py` now scans `AnalysisProcedureError(...)` calls as code sites (one-line `HELPERS` addition), so the existing catalogue tests cover these codes.

Interpretation codes (in `interpretation_code`): `significance`, `ttest`, `paired_ttest`, `anova`, `chi2`, `ols`, `km_groups`, `km_single`, `cox`, `arima`, `prophet`. The `verdict` param is `reject`, `fail` or `na`.

## Tests

- API: `tests/test_analyses_codes.py` (the OLS case is skipped where statsmodels is not installed; it is not installed in this dev env). `tests/test_error_codes.py` passes.
- Web: `Analyses.helpers.test.ts`, `Analyses.test.tsx`, `Notebooks.test.tsx`. tsc and eslint are clean on the touched files.

## Not done

- The Plotly figure text (axis titles such as "Fitted" and "Residual", and trace names such as "actual" and "forecast") is still built in English on the server. It is not in the audit item. It would need figure-label codes in a follow-up.
- 500 `analysis_failed_name_exc` still includes the underlying exception text from the statistics libraries, in English.
