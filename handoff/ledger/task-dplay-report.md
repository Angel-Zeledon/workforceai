# task-dplay report: data to play with instantly

Branch `feat/studio-v2-dplay` (worktree `.worktrees/sv2-dplay`), based on `feat/studio-v2-int7` (merged twice for the migration-head and notebooks syntax fixes). Design note: `design-dplay.md`. No migration was needed (no new tables or columns), so the alembic head is untouched.

## What was built

One "Add data" dialog with tabs: Upload a file / From a URL / Sample datasets / Synthetic copy / Connect a database. The Data section's empty state and its "Sample datasets" button, and the "new pipeline" dialog's empty data picker, open it.

### 1. From a URL (`POST /workspaces/{id}/data-sources/from-url`)
- `datasources/url_fetch.py` (new) + `api/data_import.py` (new). After the fetch, the file goes through the same register code as an upload: `data_sources.register_received` (extracted from `_register_normalized`, which now calls it), so the same parsers, row / cell / column limits, upload-size, dataset-count and shape plan checks, CSV canonicalisation (TSV and `;` CSV work).
- Security: http/https only; explicit ports only 80/443; no `user:pass@`; URL length cap; `security.egress.check_url` (with DNS) on the first URL and on every redirect (max 3, relative redirects resolved, each hop re-validated for scheme/port/credentials/address); transport is `guarded_http_client`, which re-checks and pins the IP at every connect (DNS rebinding); no env proxies; no cookies or auth sent. Body is read raw and decoded by us (gzip/deflate only, 1 MB steps, br/zstd refused), wire bytes and decoded bytes both count against the cap (`PYCARET_URL_IMPORT_MAX_BYTES`, default 32 MB, never above the 64 MB upload cap); streamed to disk, stops at the cap, declared Content-Length over the cap refused unread. Timeouts connect 5 s / read 10 s / total 60 s (checked per chunk, so slow-drip is cut). Format by magic bytes, not Content-Type (HTML, PDF, images, archives, OLE .xls, NUL bytes refused with advice). Rate limits per user (10/h) and per workspace (30/h), failed attempts count; global in-flight cap 4; verified email via `CurrentUser`; demo accounts blocked (`demo.RESTRICTED_ROUTES`); `PYCARET_URL_IMPORT_ENABLED=false` switch.
- GitHub `blob` links are rewritten to raw links; Google Sheets "publish to web" (`pubhtml`/`pub`) and `/edit` share links to the CSV export.
- 14 coded errors `url_*` (en+es). Stored `source_url` has no query string or fragment.

### 2. Sample gallery (`GET /dataset-gallery`, `POST .../data-sources/from-gallery`)
- 22 datasets in `datasources/samples.py` + `samples_manifest.json` (source and licence per dataset, title/description en+es, task, suggested target, rows, columns): classification 4, regression 7, time series 5, anomaly 2, clustering 2, text 2. 10 come from statsmodels built-ins whose own `COPYRIGHT` says public domain (a test reads the notice from the installed package), 12 are generated deterministically (numpy / scikit-learn generators, CC0 / BSD-3). No downloads, no new files in the image besides the manifest.
- Create returns the data source plus `suggested_task` (text maps to classification) and `suggested_target`. With a project in context the UI also creates the pipeline (checkbox, default on) using the existing dataset-snapshot and pipeline-spec endpoints.
- Left out on purpose (licence is CC BY 4.0 or permission only): iris, wine, breast cancer, digits, star98, spector, cpunish, ccard, copper.

### 3. Synthetic copy (`POST /data-sources/{id}/synthetic`)
- `datasources/synthetic.py`, numpy/pandas/scipy only. Numeric columns: Gaussian copula over ranks (empirical quantiles, repaired correlation matrix, ints stay ints, decimals and missing share kept). Categoricals go through the same copula as an ordinal latent ordered by the numeric column they relate to most, so category/number links survive; rare values (<5 when n >= 500) fold into "other". Dates: uniform in range, format kept, sorted if the source is. Ids, emails, names, phones, addresses, free text are replaced by fake tokens (never copied); high-cardinality codes keep their repetition with invented labels; constants stay. Rows capped by `PYCARET_SYNTHETIC_MAX_ROWS` (100k); source sampled to 200k rows. Name always carries "(synthetic)", `config.source = "synthetic"` plus provenance; UI badge "Synthetic" / "Sample". Only uploaded/imported files can be copied. Rate limited per user.

### UI
`AddDataImport.tsx` (three panels, badge), `AddDataDialog.tsx` (5 tabs, scrollable on 375 px), `DataSourcesSection.tsx` (empty state link, origin badges, old browse-samples modal replaced here by the new tab; it stays in the Get Started checklist), `PipelineStudioList.tsx` (empty data picker opens the dialog and pre-fills data source, task and target). en + es strings, two HelpTips (`data.urlImport`, `data.syntheticCopy`).

## Tests (final commit)
- pytest on the VPS: `test_url_fetch.py` 75 passed, `test_data_import_api.py` 36, `test_demo.py` 37, `test_error_codes.py` 7, `test_samples.py` 27, `test_synthetic.py` 23, `test_data_sources_uploads_api.py` 12, `test_upload_normalize.py` 10, `test_upload_object_store.py` 13, `test_quickstart_sample.py` 13, `test_security_upload_workspace.py` 15 passed / 1 failed.
- Blocked cases covered: private/loopback/link-local/metadata/IPv6-mapped literals, names resolving private, mixed public+private records, DNS rebinding between check and connect, redirect to metadata / to a private name / to another port / scheme / credentials, more than 3 redirects, too big (streamed, stops early), declared length, decompression bomb, unknown Content-Encoding, slow drip, transport timeouts, HTML/PDF/image/xls/archive/NUL bodies, 4xx/5xx, no cookies/auth sent, rate limits (user, workspace, failed attempts), disabled switch, demo restriction.
- vitest/tsc/eslint on the VPS (`vpsci.sh`, 7 touched files): TSC=0, ESLINT=0, 101 tests passed. Final `ALL` run on commit `ecdc2f99` (lane 1): TSC=0, ESLINT=0, 193 test files, 1763 tests passed.

## Not done / not verified
- Failures that are not from this branch (pre-existing in the VPS image/base): `test_security_upload_workspace.py::test_upload_layout_migration_is_the_single_head` (hard-codes an old head id), `test_egress.py` 5 tests (`pymysql`, `pyodbc`, `oracledb` missing in the test image), `test_egress_wiring.py` errors at setup (same missing drivers).
- The coordinator's note about lanes: lane-1 scripts were used for the later runs; the first two lane-2 runs waited ~1 h in the queue.
- Not tested with real internet: the URL path was tested with a mock transport plus the real guarded transport for the blocked/rebinding cases; one real fetch from the VPS is advisable before release. Ruff is not installed locally and the VPS scripts do not run it: Python files were not linted (line length 100 kept by hand).
- Release notes under `docs/revamp/` were not touched (CLAUDE.md forbids edits there).
- Role test for a viewer calling the new routes is not written (the writer check is the shared `require_workspace_writer`).
- The pipeline "Data step" inside an open pipeline has no data-less state (a pipeline cannot exist without a dataset); the entry points are the Data page and the new-pipeline dialog.
- Gallery: the brief says "~20 per task"; 22 in total (at least 2 per task) were shipped because only licence-clean sources were allowed.

## Decisions for the owner
1. Licences: only public-domain / CC0 / BSD data. Say if you want the CC BY 4.0 classics (iris, wine, breast cancer) added with attribution; it is one manifest entry each plus a licence allowlist change.
2. An older sample catalogue (PyCaret 3.x `datasets/index.csv`, routes `/sample-datasets` and `/from-sample`, quickstart, onboarding modal) still exists; its licences were never audited. Consider retiring it. The new routes are `/dataset-gallery` and `/from-gallery` to avoid a clash.
3. URL import is open to every verified editor, including free-plan workspaces. Add a plan gate if abuse appears; the server limits are env-tunable (`PYCARET_URL_IMPORT_*`, `PYCARET_RATE_LIMIT_URL_IMPORT_*`).
4. Hosts with `PYCARET_ALLOW_PRIVATE_EGRESS=true` (self-hosted) will let the URL import reach private addresses too (metadata and link-local stay blocked). Prod mlflow.es does not set it.
5. Synthetic copies are not differentially private; the UI says so.

---

# Security review round (task-dplay-review.md, verdict CHANGES)

Commits `90d58408` (fixes + tests) and a follow-up test commit. All must-fix and should-fix items below are done, each with a test; 9 and 11 skipped as instructed.

| # | Item | What changed | Test |
|---|------|--------------|------|
| 1 | Real wall-clock deadline | `fetch_to_file` runs the whole job (name lookup, connect, TLS, headers, body, slot) in a worker thread under `url_import_total_timeout_seconds`. At the deadline the client is closed (sockets die, blocked reads fail) and `url_timeout` is raised; the global download slot is released only when the worker really ends. The per-hop name lookup runs in its own thread with a bounded join. | `test_a_server_that_trickles_the_headers_is_cut_at_the_total_deadline` (real socket server sending the head one byte per 0.2 s), `test_a_stuck_name_lookup_is_cut_at_the_deadline`, `test_a_blocked_body_read_is_cut_at_the_deadline` |
| 2 | Synthetic leaks | Integer columns with >= 90% unique values spread evenly (KS test vs uniform) are identifiers whatever the name (dni, cedula, account, phone). Numeric columns with more than 20 distinct values are clipped to the inner 1% (5% for under 200 rows) quantiles, so the real min/max never reappear; integers with many values are interpolated, not drawn from the real set. Constant text becomes `constant_value`; nearly constant text (>= 95% one value) gets neutral labels `category_n`. Numbers, booleans and dates that are constant stay. | `test_id_like_integer_columns_are_replaced_whatever_their_name_is`, `test_real_extremes_never_reappear`, `test_constant_and_near_constant_text_is_never_copied_verbatim`, `test_numeric_and_bool_constants_stay` |
| 3 | Synthetic caps | `PYCARET_SYNTHETIC_MAX_COLUMNS` (500), `PYCARET_SYNTHETIC_MAX_CELLS` (20M, rows x columns of the copy; also bounds the source rows read), `PYCARET_SYNTHETIC_TIME_BUDGET_SECONDS` (30). Categorical ordering compares against at most 50 numeric columns. Codes `synthetic_too_many_columns`, `synthetic_too_many_cells`, `synthetic_time_exceeded` (en+es), checked in the route before reading the file and again inside `synthesize`. | `test_column_and_cell_caps_are_coded`, `test_time_budget_is_coded`, `test_wide_table_is_bounded_in_time`, API `test_synthetic_column_and_cell_caps`, `test_synthetic_time_budget` |
| 4 | Public-only policy | URL import builds its own `EgressPolicy()` (no private, no allowlist) and passes it to `check_url` and to the guarded transport (`egress.guarded_http_client(policy)` / `guarded_transport(policy)`, backward compatible). `PYCARET_ALLOW_PRIVATE_EGRESS` and `PYCARET_EGRESS_ALLOWED_HOSTS` no longer affect it. | `test_operator_private_egress_switches_never_apply_to_url_import`, `test_the_real_client_is_built_with_the_public_only_policy` |
| 5 | One answer | Private address, literal private IP, unresolvable name and refused connection all return `url_unreachable` (422) with the same message; `url_blocked` removed from code and both catalogues. | `test_private_and_unresolvable_names_get_the_same_answer`, existing blocked cases now expect `url_unreachable` |
| 6 | Plan cap in the fetch | `billing.plans.download_byte_cap` (smaller of the per-dataset limit and free storage); `check_storage_left` first; the fetch cap is lowered to it. | `test_the_plan_cap_lowers_the_byte_cap`, `test_the_plan_size_cap_stops_the_download`, `test_download_byte_cap_is_the_smaller_of_dataset_and_storage_limits` |
| 7 | Per-IP and per-user slot | Route dependency `limit_by_ip` (`PYCARET_RATE_LIMIT_URL_IMPORT_IP`, 30/h) and one running download per person (`download_slot(owner)`), besides the existing user/workspace limits and the global 4 slots. | `test_per_ip_limit_on_url_imports`, `test_one_download_per_person` |
| 8 | Lower decoded caps | URL imports use `PYCARET_URL_IMPORT_MAX_DECOMPRESSED_BYTES` (256 MB, vs 1 GB for uploads) for xlsx/Parquet through a new `decompressed_cap` argument of `register_received`, and `PYCARET_URL_IMPORT_MAX_JSON_BYTES` (8 MB) for JSON. | `test_json_links_have_a_lower_size_cap`, `test_workbooks_and_parquet_use_the_lower_decoded_cap` |
| 10 | Generic `file_unreadable` | Message no longer carries the parser text; the detail is logged only (en+es catalogue strings updated, no `{{exc}}`). | `test_unreadable_file_message_is_generic_and_logs_the_detail` |
| - | Stale test | `test_upload_layout_migration_is_the_single_head` renamed `test_migrations_have_a_single_head`: asserts one alembic head and that the upload-layout revision is in the chain. | passes |

Skipped on purpose: 9 (no new dependency, so no `defusedxml`) and 11 (CSV formula injection on export is a separate task: a cell starting with `=`, `+`, `-` or `@` is stored as is and would need prefixing when exporting).

Residual risk of the synthetic copy, now stated: low-cardinality columns (20 or fewer distinct values, for example age) still draw from the real levels, and the copy is not differentially private.

## Totals on the review-round commit (VPS)
- pytest: `test_url_fetch` 83, `test_synthetic` 30, `test_samples` 27, `test_data_import_api` 44, `test_error_codes` 7, `test_demo` 37, `test_security_upload_workspace` 16 (the single-head test now passes), `test_data_sources_uploads_api` 12, `test_upload_normalize` 10, `test_upload_object_store` 13, `test_quickstart_sample` 13: all passed.
- Web: see the line below.
- Web on `5396460a`: tsc 0, eslint 0; full vitest `ALL`: 192 of 193 files passed (1762 of 1763 tests). The one failure, `PipelineStudio.steps.test.tsx` ("has its six steps in order", a 3.8 s timing-sensitive test of code this branch does not touch), passed on an immediate re-run together with `AddDataImport.test.tsx` (34 tests). The previous full run on the same code base (before the review round) was 193/193.
