# task-pol-a2 report (PKG-A2 subset, branch feat/studio-v2-pola2)

Scope: data-quality text from codes, data-source delete warning, connections errors/gating, Plotly es locale.

| Item | Status |
|---|---|
| A2-1 delete warns about dependents | Fixed. New `GET /data-sources/{id}/usage` (experiments, analyses, retrain schedules); dialog shows counts, red delete button, error reset on close. Tests: API + web. |
| A2-2 quality text from codes | Fixed. Server sends `params` on every warning and quality component, `measure_code` on leakage scores, `reason_code` + `params` on the suggested task. Web maps to `data:warningText.*`, `quality.detail.*`, `quality.reason.*`, `quality.measure.*`, `quality.explanation`; falls back to the server English text for unknown codes or an older server. |
| A2-3 missing warning kinds | Fixed: `duplicate_columns`, `high_correlation`, `outliers` in `WARNING_KIND_KEY` and `data.warningKinds`. |
| A2-4 AddDataDialog test error | Fixed: `error_code` in the client type, shared `useConnectionTestError` (new `components/connectionTestError.ts`). |
| A2-5 `invalid_config` | Fixed (code set + en/es string). |
| A2-6 Connections errors/gating/confirm | Fixed: list and test errors shown, Test/Browse/Delete hidden for read-only roles, native `confirm()` replaced by a Dialog that lists dependent data sources (client-side from the data-source list). |
| A2-7 Browse gating + link | Fixed: gated; success banner links to Datasets. |
| A2-11 Plotly es locale | Fixed without a new dependency: Spanish dictionary inlined (`plotlyLocaleEs.ts`, adapted from plotly.js-locales/es), lazy-loaded only in Spanish, applied in `LazyPlot` via `config.locale/locales` so every chart gets it. |
| A2-8, A2-9, A2-10, A2-12..19 | Not in this assignment; not touched. |

Error codes introduced (snake_case, for ERRS map): none are HTTP error codes. Data codes: warning `kind` values unchanged; suggestion `reason_code` = no_target, constant_target, time_series, label_binary, label_multiclass, discrete_binary, discrete_multiclass, continuous, fallback; leakage `verdict` = certain|suspicious; `measure_code` = pearson|nmi. C1-5 can now consume `reason_code`.

Tests: API test_data_source_usage_api.py (2), test_profile_signals.py (40 pass); web Connections.test, DataSourcesSection.test (6 pass), dataQuality.text.test, LazyPlot.test, data.i18n fixtures updated (full run results in final message).
