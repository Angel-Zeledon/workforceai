# Task SHEETS report: =PREDECIR() in Google Sheets and Excel

Branch `feat/studio-v2-sheets` (worktree `sv2-sheets`). Design: `design-sheets.md`. Nothing published anywhere.

## Built

- Google Sheets: `services/api/pycaret_server/integrations/assets/sheets/Code.gs` (one pasteable file). `PREDECIR`, `PREDECIR_PROB`, mlflow menu + sidebar (key in user properties, write-only), CacheService per-row cache (6 h), chunks of 500 rows, 24 s budget under the 30 s limit, localized `ERROR:` texts in the cell.
- Excel: custom-functions add-in `.../assets/excel/` (manifest.xml, functions.js, functions.json, taskpane.html/js): `MLFLOW.PREDECIR`, `MLFLOW.PREDECIR_PROB`, key + cache in `OfficeRuntime.storage`. Served by the API at `/api/v1/integrations/excel/{manifest.xml,assets/*}` (public static files, icons generated). Choice justified in the design note.
- API: columnar predict body `{columns, values}` with header matching (`row_mapping.py`, response `column_mapping`, coded 400/413/422, 3 new en+es error codes plus 2 for the kit routes); `GET /deployments/{id}/sheets-kit`, `GET /deployments/{id}/sheet-template?format=csv|xlsx`. CORS and per-key limits verified (no code change needed, tested); predict-only key is enough.
- UI: deployment tab "Sheets and Excel" (`SheetsTab.tsx`), en+es i18n and help text. Docs en+es: `guides/deployments/sheets-and-excel` (added to nav, es stamped).

## Tests

Final commit `831aa430`: vitest ALL (tsc 0, eslint 0) 208 files passed, 1917 tests passed, 2 skipped (the skips are the fixtures-drift checks, which only run in a full checkout). Pytest on the code commit (VPS): test_sheets_integration 26, test_deployment_endpoint 9, test_error_codes 7, test_public_api 627, all passed; test_security_deploy_authz 25 passed on the earlier commit (route untouched since). The Node tests run on a snapshot in `apps/web/src/integrations/fixtures` because the CI container only has apps/web; copy the shipped files there when they change (a vitest drift check fails in a full checkout otherwise). Test files: `services/api/tests/test_sheets_integration.py` (26), `apps/web/src/integrations/sheets.gs.test.ts`, `excel.functions.test.ts`, `apps/web/src/components/deploy/SheetsTab.test.tsx`. Earlier run on the previous commit: test_sheets_integration 26 passed, test_error_codes 7, test_security_deploy_authz 25, test_public_api 627; tsc and eslint clean. One failure found and fixed: the predict OpenAPI body `required: ["rows"]` is now `anyOf rows | columns+values` (test updated).

## Not verified

- Never run in real Google Sheets or Excel (no accounts / Office here). Logic is tested in Node with mocks of the platform APIs. The Excel manifest follows Microsoft's shared-runtime shape but was not validated by `office-addin-manifest validate` nor sideloaded.
- Apps Script asks each user to authorise external requests the first time.

## Decisions for the owner

- CORS stays wildcard without credentials on open predict routes (the key travels in a header, the add-in sends `credentials: 'omit'`); the add-in is served from the same API, so the default case is same-origin.
- Sheets key lives in user properties (falls back to script properties set by hand). The script cache is shared by users of the same script copy (no key in it).
- `rows` requests have no new row cap; only the new columnar form is capped (5000 rows, 500 columns).

## To publish later (owner)

- Google Workspace Marketplace: convert to an Editor add-on (standalone Apps Script project, `appsscript.json` with scopes `script.external_request`, `script.container.ui`, `spreadsheets.currentonly`), Google Cloud project, OAuth consent screen + brand verification (sensitive scopes review), privacy policy and terms URLs, listing assets, then submit. Custom functions in a published add-on need the add-on to be installed, not just the script pasted.
- Microsoft AppSource: Partner Center account, host the add-in on the production https domain, validate the manifest (`npx office-addin-manifest validate`), replace the placeholder icons (16/32/80 PNG) with brand ones, set a stable support URL, privacy and terms, then submit for validation. Until then, sideload or deploy via Microsoft 365 admin centre (Integrated apps).
- Both stores: decide pricing/branding name ("mlflow" vs "mlflow.es"), screenshots, and a test account with a public demo deployment for reviewers.


## Security review fix round

Done: M1, M2, M3 and S1 to S9 as listed in `design-sheets.md` ("Security review round"). Residual: the add-in files are same-origin with the app (CSP and no-sink mitigations only; a separate origin is the real fix). Row cap on the legacy `rows` path is now the cell cap (250 000) plus the 4 MB body cap. Known limitation: cells no longer show the server's reason for a 422; they say the model could not score the rows and to check headers against the columns listed on the Sheets and Excel tab.

Fix-round totals (commit after 749765dc): vitest ALL tsc 0, eslint 0, 208 files, 1925 passed, 2 skipped. pytest: test_sheets_integration 39, test_deployment_endpoint 9, test_error_codes 7, test_security_deploy_authz 25, test_public_api 627, all passed. (The run printed a bash syntax error from the shared vpspy2.sh after the results; the tests themselves finished.)
