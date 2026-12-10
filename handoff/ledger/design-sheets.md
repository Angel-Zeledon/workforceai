# Design: =PREDECIR() in Google Sheets and Excel (market-research item 7)

Branch `feat/studio-v2-sheets`. Nothing is published to any marketplace.

## What

A spreadsheet user calls a deployed model from a cell:

- Google Sheets: Apps Script (one `Code.gs`), functions `PREDECIR(endpoint, range[, values])` and `PREDECIR_PROB(endpoint, range[, values][, class])`, plus a sidebar (menu mlflow > API key) that stores the key in the user's script properties.
- Excel: Office custom-functions add-in, same two functions as `MLFLOW.PREDECIR` / `MLFLOW.PREDECIR_PROB`, key in `OfficeRuntime.storage`.
- API: columnar predict body with header matching, kit + sample-sheet routes, public add-in files.
- UI: deployment page tab "Sheets and Excel" (es: "Sheets y Excel"); docs `guides/deployments/sheets-and-excel` en+es.

## Choice for Excel: custom-functions add-in (not Office Scripts / Power Query)

- Must be callable from a cell. Office Scripts cannot be called from a cell formula and need Microsoft 365 business + Power Automate. Power Query is a refreshable data load: needs a credentials dialog per source, stores the key in the workbook's query or the data-source cache, and cannot be a `=FUNC()`.
- A custom-functions add-in works in Excel on Windows, Mac and the web, spills arrays, supports cancellation, and has per-user storage (`OfficeRuntime.storage`) that is not part of the workbook.
- Cost: a manifest must be sideloaded (or later published). The add-in is served by our own API (`/api/v1/integrations/excel/...`), so it needs no extra hosting and it is same-origin with the instance. Manifest/files are plain; not validated inside real Excel in this task (see open questions).

## Function semantics (identical in both)

- `endpoint`: slug, or a full `https://.../predict` URL. A slug expands with the base URL (default prefilled for the deployment; changeable in the sidebar/panel for self-hosted). `http://` is refused.
- One range with a header row: output has the same height; first cell is the label (`prediccion` / `prob`), then one value per row. Header range + values range: only values.
- `PREDECIR_PROB`: no class = probability of the predicted class (confidence); with a class (case-insensitive) = that class. Excel passes a single cell to a range parameter as a 1x1 matrix, so "full range followed by one cell" is read as the class (documented in the code).
- Errors are text in the cell starting `ERROR:`, localized (es/en by locale), never a bare `#VALUE!`. Server `detail` is shown for 4xx other than 401/403/404/429 (e.g. missing columns).
- Blank rows are skipped (answer `''`), dates go as ISO strings, `''` is sent and the server turns it into a missing value.

## Limits (documented in the docs page and respected in code)

| Limit | Value | Where |
|---|---|---|
| rows per formula | 5000 | client (`MAX_ROWS`) and server (`MAX_COLUMNAR_ROWS`, 413 coded) |
| rows per HTTP request | 500 | client chunking; one request for a normal sheet |
| Apps Script custom function runtime | 30 s | client stops launching chunks after 24 s (`BUDGET_MS`); remaining rows get a "recalculate" error, finished chunks are cached so a recalculation resumes |
| Apps Script quotas | UrlFetch calls/day per account | 500 rows/call => up to millions of rows/day; documented |
| Apps Script cache | 6 h, batches of 100 keys | `CacheService.getScriptCache` (shared by all users of the script; keys are hashes of url+headers+row, no key material) |
| Excel cache | newest 3000 rows in `OfficeRuntime.storage` (+ in memory) | survives reopening the workbook |
| per-key rate limit | `rate_limit_api_key` = 600 / 60 s (existing) | 429 + `Retry-After`; the cell shows the seconds; a failed chunk stops the rest |
| public deployment per IP | `rate_limit_public_predict_ip` = 60 / 60 s (existing) | same |

Rate limits were checked, not changed: per-key limit already applies to predict calls with a key and the middleware exposes `Retry-After` / `X-RateLimit-*` to browsers (tested).

## API

- Predict accepts `{"columns": [...], "values": [[...]]}` as an alternative to `rows` (same two routes). New `pycaret_server/row_mapping.py`: header -> model column by exact, then normalised (case, accents, `space - _ . /`), then compact (no separators). Unknown headers are kept (reported in `ignored_columns`), blank headers skipped, short rows padded, `''` -> `None`; two headers on the same model column -> coded 422; empty/malformed -> coded 400; > 5000 rows or > 500 columns -> coded 413. Response gains `column_mapping` (null for `rows` requests). Existing `rows` behaviour is unchanged (no new cap there).
- `GET /deployments/{id}/sheets-kit` (member): script prefilled (slug, base URL, columns), formulas, manifest URL, limits. `GET /deployments/{id}/sheet-template?format=csv|xlsx&lang=` : headers + one example row (CSV with BOM, XLSX via the existing openpyxl dependency, with a "how to use" sheet); 409 coded when the columns are unknown.
- `GET /integrations/excel/manifest.xml`, `/integrations/excel/assets/{functions.js,functions.json,taskpane.html,taskpane.js,icon-{16,32,64,80}.png}`: public static files (allowlist; no data). Icons are generated PNGs.
- Scopes: no change needed. A `predict`-only key can call both predict routes (already true), cannot write (tested); `read` key gets 403 on predict (tested). The kit routes are GET, so a `read`/`write` key works, `predict` key does not (they are for the logged-in owner in the UI).

## CORS (Excel add-in)

Existing `PredictCorsMiddleware` is already the right shape: only the two predict routes, only for `public` / `api-key` deployments, `Access-Control-Allow-Origin: *`, never `Allow-Credentials`, `Allow-Headers: content-type, x-api-key, x-pycaret-key`, `Methods: POST, OPTIONS`, and it exposes the rate-limit headers. A wildcard is acceptable because the credential is a header key (not a cookie) and the add-in sends `credentials: 'omit'`. Narrowing to the add-in origin would break self-hosted instances and anyone calling a different mlflow from the add-in. Because the add-in files are served by the same API, the default case is same-origin and needs no CORS at all. `workspace` deployments and every other route stay closed (tested incl. the new kit routes). No code change was needed; tests added.

## Where the key lives

- Sheets: `PropertiesService.getUserProperties()` (per user, per script). Reads fall back to script properties so a team can set one by hand. The sidebar only writes; its status call returns `hasKey`, never the key. The script never touches the sheet for the key and never logs.
- Excel: `OfficeRuntime.storage` (per user, per device), written by the task pane. Not in the workbook, not in the manifest.
- The generated script carries only slug, base URL, column names.

## Tests

- pytest `test_sheets_integration.py`: row mapping unit tests, predict via columns/values with a predict-only key, errors, CORS, per-key 429 with exposed headers, kit/template/manifest/assets.
- vitest `src/integrations/sheets.gs.test.ts` runs `Code.gs` in a Node `vm` with mocks of UrlFetchApp, CacheService, PropertiesService, Utilities, Session; `excel.functions.test.ts` runs `functions.js` with mocks of fetch, OfficeRuntime.storage, CustomFunctions, Office; `SheetsTab.test.tsx` for the UI.

## Open questions

1. Not run inside real Google Sheets / Excel (no accounts, no Office): the manifest and runtime behaviour (1x1 matrix, `onCanceled`, shared runtime) follow Microsoft's documented shape but need a manual sideload test. Validate with `npx office-addin-manifest validate manifest.xml`.
2. Apps Script custom functions that call `UrlFetchApp` need the user to authorise the script once (external-request scope); the first formula can show a permission prompt.
3. The script cache is shared by every user of the same script copy: identical rows from two users share an answer (no key involved). Fine for a single-team sheet.
4. Marketplaces are the owner's decision (see report for what is needed).


## Security review round (task-sheets-review.md): what changed

Must-fix
1. Key only goes to the configured server. The endpoint argument is the deployment slug; an absolute URL is accepted only when its origin equals the configured base URL (sidebar / task pane setting, default = the address the script or add-in was served with) and the path is `/api/v1/deployments/<slug>/predict`. Anything else is an error cell and no request is made. Keys are stored per base URL (`MLFLOW_API_KEY@<origin>` user property; `mlflow.apiKey@<origin>` add-in storage), so changing the address never reuses a key. The sidebar / panel shows the host next to the key status and warns when it is not the home address.
2. Sample sheet: strings starting with `= + - @ 	 ` get a leading apostrophe in the CSV; in the XLSX every text cell is stored as a string (never a formula) with the quote-prefix style. Numbers stay numbers.
3. Size: `predict_max_cells` (250 000, rows x columns) for both bodies, 413 coded, checked before dicts are built; unmatched headers are dropped before rows are built when the schema is known (still listed in `ignored_columns`); `PredictBodyLimitMiddleware` caps the body (`predict_max_body_bytes`, 4 MB) on Content-Length and while streaming, before parsing, with CORS headers intact. Applies to the existing `rows` path too.

Should-fix (all done except where noted)
- S1 CSP + referrer + nosniff on every add-in file (task pane: scripts only from self and appsforoffice.microsoft.com, framed by Office domains only; static files: `default-src 'none'; sandbox`). Residual risk: files are same-origin with the app (the SPA keeps its refresh token in localStorage); a separate origin was not possible here. The task pane has no sink (textContent only) and loads only office.js from Microsoft; the recommended hardening is serving the add-in from its own sub-domain and setting `PYCARET_PUBLIC_URL` accordingly.
- S2 cells show only fixed, localized messages (no server detail, no exception text).
- S3 public deployments: per-IP limit only for anonymous callers; a call with an API key is limited per key (600 / min default).
- S4 `sheets-kit` and the template are `private, no-store`; per-user limit (`rate_limit_sheets_kit`, 30 / 60 s).
- S5 caches are per user (`getUserCache`) and keyed with a fingerprint of the caller's key (none = `anon`); Excel keys include the fingerprint too.
- S6 predict CORS auth-mode lookup is cached for 5 s per path.
- S7 Script Properties fallback removed.
- S8 manifest permission is `Restricted`; in prod the manifest and files refuse to be built from the Host header when `PYCARET_PUBLIC_URL` / public base URL is unset (503 coded). The served `functions.js` / `taskpane.js` carry this server's address as default.
- S9 host shown next to the key and a warning for a non-home address.
