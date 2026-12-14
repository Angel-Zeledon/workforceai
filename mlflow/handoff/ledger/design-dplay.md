# design-dplay: data to play with instantly (2026-11-29)

Goal: a developer with no data gets a dataset in seconds. One "Add data" dialog, tabs
Upload / From a URL / Sample datasets / Synthetic copy (+ existing Database).

## 1. From a URL  `POST /workspaces/{ws}/data-sources/from-url`
Body `{url, name?, description?, sheet_name?}`. Editor+ (require_workspace_writer), verified email
(CurrentUser already gates), demo accounts blocked (route added to `demo.RESTRICTED_ROUTES`).
Pipeline: `datasources/url_fetch.py` downloads to a staging file, sniffs the format, then the
same register code as an upload runs (csv: canonicalise + summary; xlsx/parquet/json: normalize.*),
with the same plan checks (dataset count / upload size / shape) and row/cell/column limits.
Result is a normal `csv_upload` data source with `source_format`, `source_url` (host+path, query
stripped), `source_filename`.

Security (SSRF is the main part):
- http/https only, no user:pass, explicit port only 80 or 443, host present, URL <= 2048 chars.
- `security.egress.check_url` (resolving) on **every hop**; the transport is
  `guarded_http_client` which re-checks and pins the IP at every TCP connect (DNS rebinding).
  Private/loopback/link-local/metadata blocked; the operator switches (`ALLOW_PRIVATE_EGRESS`) are
  honoured like for the HTTP connector.
- Redirects followed manually, max 3, each re-validated (scheme, port, creds, address).
- No env proxies. `Accept-Encoding: gzip` only; body is read **raw** and decoded by us
  (gzip/deflate, incremental, output capped); br/zstd/other encodings refused. Raw and decoded
  bytes both count against `PYCARET_URL_IMPORT_MAX_BYTES` (default 32 MB, never above the upload cap).
- Streamed to disk, stops the moment the cap is passed; declared Content-Length over cap refused early.
- Timeouts: connect 5 s, read 10 s per chunk, total 60 s (checked per chunk: slow-drip is cut).
- Type sniffing by magic bytes, not by Content-Type: `PAR1` parquet, `PK` zip -> xlsx container
  (checked), OLE2 (.xls) refused, html/xml/pdf/images/archives refused with "this is a web page"
  message, text starting `[`/`{` -> JSON, else CSV/TSV (separator sniffing already in csv_text).
- Limits: per user and per workspace sliding-window rate limits, global in-flight cap (4).
- Convenience rewrites (known hosts only): `github.com/o/r/blob/b/p` -> `raw.githubusercontent.com/o/r/b/p`;
  Google Sheets `.../d/e/<id>/pubhtml` -> `.../pub?output=csv`, `/d/<id>/edit...` is NOT rewritten
  (private sheets would need auth) except `/pub` -> adds `output=csv`.
- Errors (en+es): url_invalid, url_has_credentials, url_port_not_allowed, url_blocked,
  url_unreachable, url_timeout, url_too_many_redirects, url_http_status, url_too_large,
  url_not_data, url_unsupported_type, url_encoding_unsupported, url_import_busy.

## 2. Sample gallery  `GET /dataset-gallery`, `POST /workspaces/{ws}/data-sources/from-gallery` (the old `/sample-datasets` + `/from-sample` catalogue from PyCaret 3.x stays untouched; its licences were never audited)
`datasources/samples.py` + `samples_manifest.json` (id, titles/descriptions en+es, task, target,
rows, columns, origin, source, licence). 22 datasets: 10 from statsmodels built-ins (only modules
whose own `COPYRIGHT` says public domain), 12 generated deterministically from numpy/sklearn
generators (our own, CC0). No downloads, no new files in the image. A test enforces the licence
allowlist {public-domain, CC0-1.0, BSD-3-Clause}, id parity and rows/columns accuracy.
Excluded on purpose (licence is CC BY 4.0 / permission-only): iris, wine, breast cancer, digits,
star98, spector, cpunish, ccard, copper.
Create returns the data source plus `suggested_task` (text -> classification), `suggested_target`; the UI creates
the pipeline with the existing pipeline-spec endpoints when a project is known (checkbox, default on).
Same plan checks as upload. Rate limited per user (cheap). Demo allowed (small, quota-checked).

## 3. Synthetic copy  `POST /data-sources/{id}/synthetic`  `{rows, name?, seed?}`
`datasources/synthetic.py`, numpy/pandas/scipy only. Per column classification:
numeric -> Gaussian copula over ranks (empirical quantile marginals, correlation of normal scores,
Cholesky with jitter; ints stay ints, missing rate kept); categorical (low cardinality) -> sampled
by frequency, conditioned on the copula (category = quantile bucket of its latent normal, ordered by
frequency, preserves association with numerics cheaply) ; datetime -> uniform in [min,max]
(+format preserved); boolean like categorical; id-like / email / name / free text / near-unique
strings -> fake tokens (`id_000123`, `user123@example.com`, `Person 123`, `text sample 123`), never
copied; constant columns stay constant. Rows cap `PYCARET_SYNTHETIC_MAX_ROWS` (default 100k),
default = min(source rows, cap). Source read capped at 200k rows (sample). Name
`<source> (synthetic)`, `config.synthetic = {source_data_source_id, rows, seed}`; UI shows a
"Synthetic" badge. Safety: for every categorical value that appears fewer than 5 times in the
source, it is folded into "other" (rare values can identify a person). Not differential privacy;
the UI says so.
Same register path (plan checks) as upload.

## UI
`AddDataDialog` gets tabs `file | url | samples | synthetic | database`. Empty states on the Data
section and on the pipeline "new pipeline" dialog open this dialog (pipeline one with a project id
so a pipeline can be created at once).

## Open questions
- Whether CC BY 4.0 classics (iris, wine) may be added with attribution (owner call).
- URL import for workspaces on the free plan is allowed; owner may want a plan gate.
