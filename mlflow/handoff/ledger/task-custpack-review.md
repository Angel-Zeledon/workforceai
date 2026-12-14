# Security review: custpack (feat/studio-v2-custpack)

Static read only, no tests run. Files: api/customers.py, customers/{service,orders,analysis,features}.py, auth/scopes.py, config.py, MCP server.py.

## Authz (OK)
- analyze/export: workspace member (`_require_access`, any role incl. viewer) and API-key scope `read` via ROUTE_SCOPE_OVERRIDES (scopes.py); example/build: `require_workspace_writer`, default `write` scope. Source is resolved by id then access-checked against the source's own workspace (customers.py:91-105); file read goes through `read_upload_bytes(..., workspace_id=ds.workspace_id)`. No cross-workspace path found. Only `csv_upload` kind accepted, so no connector credentials are touched.
- MCP `analyze_customers` is read-only, mapped to scope `read` in TOOL_SCOPES, calls the same API with the caller's key; mapping fields length-capped. Output is aggregates plus top 10 overdue customer ids. OK.

## Memory / CPU bounds
- Rows: `pd.read_csv(nrows=max_rows+1)` then refuse above 500k rows (orders.py:60); customers cap 200k; windows validated 30-365 / 30-730; cohorts limited to 12x12 cells; ABC/products groupby bounded by rows. Per-user limits analyze 20/min, build 6/min. Build runs in the threadpool. Reasonable.
- CPU hotspot: features.py:90-95 `main_channel` uses `groupby("customer")["channel"].agg(lambda x: x.value_counts().index[0])`, a Python call per customer (up to 200k) and `customer_table` runs twice in build (train + now), so tens of seconds to minutes of CPU per build with no timeout; similarly `cohorts` `.apply(lambda x: x.n)` over up to 500k rows (analysis.py:176). Channel cardinality is unbounded, so the `one_hot_encoding` step in the generated pipeline (customers.py:268) can explode in columns.

## Build: quotas, demo, partial failure (FIX)
- `check_project_create` is called once up front, and `check_dataset_count` per dataset inside `_register` (customers.py:285), but the three datasets are committed one at a time before the project exists (customers.py:341-343). If the plan or demo cap (`demo.check_dataset_quota`) allows 1 or 2 more datasets, the build fails with 402/403 after creating 1-2 orphan datasets and no project; a retry then adds more. The report acknowledges this.
- Demo: `/customers/build` and `/customers/example` are not in demo.RESTRICTED_ROUTES, but demo quotas are enforced through `check_dataset_count` so datasets are capped (`demo_max_datasets`). Project creation in demo is not otherwise gated by this route; acceptable only if other project routes are not restricted for demo either.

## CSV export injection (FIX)
- service.py:121-130 `segments_csv` writes `customer_id` (the customer text from the uploaded file) and, for watch list, via plain `to_csv`. No neutralization of cells starting with `= + - @ \t \r`. A customer id like `=HYPERLINK(...)` in an uploaded orders file (possibly uploaded by another member) becomes a live formula for whoever opens the download. The repo has `pred_schedules/output.py` `safe_frame`/FORMULA_PREFIXES for this. (The web page only downloads the server file; no client-side CSV.)

## Leakage
- None found: all frames come from one source of one workspace; nothing cross-tenant is joined.

## MUST
1. services/api/pycaret_server/customers/service.py:121-130: neutralize formula-leading strings (customer_id index and any string column) in `segments_csv`, using the existing `pred_schedules.output` helper, and add a test with an id such as `=1+1`.
2. services/api/pycaret_server/api/customers.py:331-403: make `build` all-or-nothing: pre-check room for 3 datasets (not 1) plus the project before registering anything, and on failure after the first registration delete the datasets created so far (or register the three and the project inside one failure handler).

## SHOULD (non-blocking)
- customers/features.py:90-95: replace the per-customer lambda with a vectorized mode (e.g. groupby customer/channel size, idxmax) and cap channels to the top N plus "other" so the generated pipeline does not one-hot an unbounded column.
- Add a wall-clock guard or per-user concurrency limit around `build`.

VERDICT: FIX
