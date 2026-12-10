# Task report: ready-made use cases (branch feat/studio-v2-cases)

Worktree: `.worktrees/sv2-cases`. Nothing pushed.

## What shipped
- Eight cases, en + es. The four old ids keep working (`churn-prediction`, `price-regression`,
  `credit-default`, `customer-segmentation`, now version 2 on new synthetic data) plus
  `sales-forecast` (time series), `lead-scoring`, `transaction-anomaly`, `product-demand`.
- Synthetic data: `services/api/pycaret_server/use_case_data.py` (fixed seed per dataset,
  `python -m pycaret_server.use_case_data --out datasets`). CSVs `datasets/caso_*.csv`
  (all under 200 KB) plus rows in `datasets/index.csv`. Missing values, rare categories,
  typos in a numeric column, dates as text, absent weeks. No real people or third-party data.
- Registry `use_case_templates.py` (task, target, models, column-editor steps, forecast
  settings, 5-fold CV, metric, expected range, columns). Texts in `use_case_text.py`
  (problem, who, metric why, models why, per-column meaning, per-step reason, own-data tip).
- API: `GET /use-case-templates?lang=`, `GET /use-case-templates/{id}/data-template?format=csv|xlsx&lang=`,
  `GET /workspaces/{ws}/use-case-templates/usage` (already-used detection, no migration: by sample
  dataset), existing `POST .../use` unchanged.
- Web: gallery cards (icon, problem, who, time, task, "Already started"), detail panel (problem,
  how it works, data table with column meanings, recommended steps with reasons, models, metric
  with HelpTip and expected range, own data with CSV/XLSX download), Try it lands on
  `?step=train`; used case offers "Open my project" / "Create another". Loading, empty, list error,
  usage error (ignored), download error, read-only states. Focus moves to the panel heading.
- Docker: `Dockerfile.api` already `COPY datasets ./datasets` and `.dockerignore` keeps it; a test
  asserts both and that the eight files exist.

## Measured scores (full sample, 5-fold CV, run through the API)
| case | metric | measured | documented range |
|---|---|---|---|
| churn | AUC | 0.67 - 0.71 | 0.65 - 0.75 |
| sales forecast | MASE | 0.70 (ETS) - 1.37 (naive) | 0.6 - 1.5 |
| credit risk | AUC | 0.71 - 0.76 | 0.68 - 0.78 |
| price | MAE EUR | 23.6k - 31.1k | 20k - 34k |
| lead scoring | AUC | 0.75 - 0.79 | 0.72 - 0.82 |
| demand | MAE units | 12.4 - 18.0 | 10 - 20 |
| segmentation | silhouette (k=4) | 0.58 | 0.50 - 0.65 |
| anomaly | planted anomalies in top 5% | 0.67 - 0.87 | 0.6 - 0.9 |

Clustering and anomaly trials carry no metrics, so those two come from
`scripts/measure_use_cases.py` (reproduces the check on the case sample using the pipeline steps).
The supervised and forecast ranges are enforced by the `slow` test
(`pytest -m slow services/api/tests/test_use_case_cases.py`, 6 pass, 2 skipped by design).

## Tests
- `test_use_case_cases.py` (new): generator determinism, committed files equal generator output,
  < 2 MB, catalog rows match, truth not in the file, text coverage per column/step in both languages,
  localised list, CSV/XLSX template columns match dataset header, usage, Docker, and every case
  trains end to end on a small inline sample (55 passed non-slow).
- `test_use_case_templates.py` (updated to 8 cases, columns equal header), `test_demo.py` title.
- Web: `UseCaseTemplates.test.tsx` rewritten (14 cases incl. a11y focus, used case, errors,
  downloads), `workspaces.i18n.test.tsx` pseudo-locale for gallery + detail. VPS CI: tsc 0,
  eslint 0, tests pass. ruff clean on touched files, `test_error_codes` passes (no new codes).

## Notes / risks
- Time budget: model fitting is about 3 s per model on this data. On this Windows box a run takes
  50-140 s only because every trial's engine setup spends ~15-35 s in `get_installed_modules`
  (importlib.metadata scan of ~1000 distributions, repeated per setup) and first imports of
  lightgbm/xgboost/catboost. Not touched (engine); on the Linux image with warm imports it should be
  far lower, but I could not verify "< 1 min on 2 CPUs" here. Worth caching that scan in the engine.
- Free plan: each case registers one data source (limit 10 datasets; 8 cases fit). Demo accounts: the
  `use` route is not demo-restricted; demo dataset cap (5) applies with the existing clear error.
- Old projects made from v1 templates (employee, diamond, credit, jewellery) are not detected as
  "already used" for the new ids; the new data sources have new names.
- The i18n `useCases.items.*` keys were removed; API text now carries the translations.
- Not done: no screenshot/browser pass of the new panel (tests only).
