# Design: Customer pack "Mis clientes" (CUSTPACK, 2026-12-07)

Branch `feat/studio-v2-custpack` (worktree `sv2-custpack`, base main 2b5700de). Market Ola 1 (rows 1 and 12): from an orders table (customer, date, amount; optional order id, product, channel) get, in plain words: key numbers, RFM segments, ABC (customers and products), cohorts, a no-ML "overdue customers" watch list, and, with one click, the per-customer tables and two ready pipelines (churn = classification, 12-month value = regression) plus a scoring table.

## What exists and is reused
- Data sources: `DataSource(kind=csv_upload)` + `register_received` (all upload limits, plan limits, storage, lineage-free) as the synthetic copy route does (`api/data_import.py`). Only file sources (csv_upload) are accepted as orders input (same restriction as the synthetic copy); database sources are "import as file first". Frame is read with `read_upload_bytes`.
- Projects/pipelines: staged like `_stage_quickstart` / use-case templates (Project + ProjectMember + Experiment + PipelineSpec + Dataset row), steps in the Pipeline Studio vocabulary (`drop_columns`, `imputation`, `one_hot_encoding`, `standard_scaler`). Training, results, deployment, batch scoring, schedules, reports (PDF ES/EN) and actions are the existing ones: the scoring table is an ordinary dataset to feed batch predictions / scheduled predictions.
- Rate limits (`enforce_limit`), plan checks (`check_dataset_count`, project limit), coded errors (`ApiError` + `errors.json` en/es), scopes (`ROUTE_SCOPE_OVERRIDES`), OpenAPI tag, web `HelpTip`, `PageHeader`, i18n namespaces `data` + `help/data`.
- Not reused because not in this branch's base: dataprep recipes, Data Doctor, auto feature engineering (merged later by the controller). The builder is therefore a self-contained pure-pandas module; the data-quality notes it emits use the same wording style and can be swapped for Data Doctor later. No new dependencies (pandas/numpy only).

## Module `pycaret_server/customers/`
- `mapping.py`: `detect_mapping(columns)` by English/Spanish name hints; `validate_mapping`.
- `orders.py`: `clean_orders(df, mapping)` -> normalised frame `customer, date, amount[, product, channel]` plus counts of dropped rows (bad date, bad amount, empty customer), refunds (amount <= 0, left out, counted), line items merged to orders when an order id is mapped. Amounts accept `1,234.56`, `1.234,56` and currency symbols. Dates parsed day-first only when unambiguous else month-first (pandas `format='mixed'`). Caps: `customers_max_rows` (500k orders), `customers_max_customers` (200k).
- `analysis.py` (pure, deterministic, no ML): `kpis`, `rfm`, `abc`, `cohorts`, `watch_list`, `findings`.
- `features.py`: `customer_table(orders, cutoff)` features as of a cutoff date, `labels(orders, cutoff, churn_days, value_days)`; training cutoff = last date - max(window), so no feature sees the future (leakage by date cut-off); scoring table uses the last date.
- `build.py`: creates the datasets + project + pipelines (transactional).

## Definitions (shown in the UI with "?")
- Recency = days from last order to the day after the last order in the file; Frequency = orders; Monetary = total spent.
- RFM score 1-5 per axis from percentile rank with ties sharing a score (so "1 order" customers all get the same F). Segment rules (first match): champions (R>=4,F>=4), cant_lose (R<=2,F>=4), loyal (F>=4 or R>=3,F=3), new (R>=4,F=1), promising (R>=3,F=1..2 ... ), potential_loyal (R>=4,F in 2..3), need_attention (R=3,F<=2), at_risk (R<=2,F=3), about_to_sleep (R=2,F<=2), hibernating (R=1,F<=2 with value above lowest), lost (R=1,F=1). Names are codes, text en/es in the web catalogue, each with a "what to do" sentence.
- ABC: customers (and products) sorted by revenue; A = first 80% of revenue, B = next 15%, C = last 5%.
- Cohorts: first-order month; retention = share of cohort ordering in month +k (k 0..11), last 12 cohorts; plus revenue per customer.
- Overdue watch list (no ML): customers with >= 2 orders whose days since last order > 2 x their own average gap and who ordered in the last 365 days; sorted by value.
- Churn label: no order in the `churn_days` after cutoff (default 90; 30..365). Value label: revenue in the `value_days` after cutoff (default 365, 30..730; shrunk when history cannot support it, with a finding saying the real window).

## API (prefix /api/v1; en+es coded errors; OpenAPI; roles like neighbours)
- `POST /workspaces/{ws}/customers/example` (writer, rate limited): generates a deterministic example orders dataset (about 1,500 customers, 2 years, 3 channels, 8 products) as a normal csv_upload source.
- `POST /data-sources/{id}/customers/analyze` (member; scope `read`; rate limited 20/min/user): body `{mapping?, churn_days?, value_days?, options}`; returns `{mapping, detected, columns, kpis, findings[], rfm{segments[]}, abc{customers, products?}, cohorts{months, rows[]}, watch_list[], truncated}`. Findings are `{code, severity: info|warning|blocker, params}` (text in the web catalogue). Never 500 on a bad file: coded 422.
- `POST /data-sources/{id}/customers/export` (member, `read`): same body plus `kind: segments|watch_list`; CSV download (customer id, R, F, M, scores, segment, ABC class, days since, overdue flag).
- `POST /data-sources/{id}/customers/build` (editor+, rate limited 6/min, plan dataset count x3, project limit): creates 3 datasets (`<name> - churn training`, `<name> - value training`, `<name> - customers now`), one project "Customers: <name>" with pipelines "Churn risk" and "12-month value" (algorithms lr/rf/gbc and lr/rf/gbr style ids as the existing churn/regression cases use; steps drop id, impute, one-hot, scale), returns ids. Refuses (blocker findings) when history < 60 days or fewer than 50 customers with orders at the cutoff.
Errors: `customers_source_unsupported`, `customers_columns_missing`, `customers_mapping_invalid`, `customers_too_many_rows`, `customers_too_many_customers`, `customers_no_valid_orders`, `customers_history_too_short`, `customers_too_few_customers`, `customers_window_invalid`.

## UI (web, en + es, light/dark, 375 px)
Page `/workspaces/:wsId/customers` ("My customers"), reached from Datasets header ("My customers" button) and from the dataset menu: step 1 pick an orders dataset (or "Try with an example"); step 2 column mapping (auto-detected, three selects + optional) with plain-language labels and HelpTips; step 3 results in tabs: Overview (key numbers + findings), Segments (RFM table with bars and "what to do"), Best customers (ABC), Cohorts (heat table), Watch list (overdue); actions: download CSV, "Build prediction models" (churn window and value window in a collapsed "Advanced"; defaults need no change), result links to the new pipelines and datasets. Reuses `PageHeader`, `Card`, `HelpTip`, existing button/select/tabs components.

## Limits, privacy
Row caps above, response lists capped (watch list 200, ABC top 20 ids), analysis time budget by size caps only (vectorised pandas, O(n log n)); customer ids appear only to workspace members. No LLM is called. No euro promises: value is "revenue in the next N days, estimated by a model trained on your history"; findings say when history is short.

## Public API / MCP
Routes are in the public API (scope table: analyze/export `read`, build `write`, example `write`). Hosted MCP: one read-only tool `analyze_customers(dataset_id, ...)` returning kpis + segments + findings, with the mapping auto-detected, only if the SDK client change stays trivial; otherwise listed as not done.

## Open questions
Scored list with model output needs a trained+deployed model (existing batch predictions on the "customers now" dataset); not automated in this task. Store/CRM connectors are Ola 2.
