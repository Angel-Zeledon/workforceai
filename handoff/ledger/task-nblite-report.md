# Task NBLITE report: notebooks that run in the browser

Worktree `.worktrees/sv2-nblite`, branch `feat/studio-v2-nblite`, 5 commits (ec21e324 .. 332a7087). Nothing pushed.

## What was built

- **API** (`services/api/pycaret_server`): `PYCARET_NOTEBOOK_BACKEND=lite`, `PYCARET_NOTEBOOK_ORIGIN` (validated: origin only, no path/wildcard/credentials; https and required in prod), `PYCARET_NOTEBOOK_MAX_BYTES` (10 MB), `PYCARET_NOTEBOOK_SAMPLE_MAX_BYTES` (20 MB). `lite` is allowed with open sign-up (docker still is not). `/auth/config` exposes backend, origin and both limits. Session endpoints (start, heartbeat, stop) answer 409 `notebook_sessions_unavailable_in_browser_mode` in lite. `GET /notebooks/{id}/content` returns `sha256`; `PUT` takes `base_sha256` (null = never saved) and answers 409 `notebook_version_conflict` with `current_sha256`; over-limit saves answer 413 `notebook_too_large`. New `GET /data-sources/{id}/notebook-sample`: CSV (whole file or first N rows) capped at `min(max_bytes, server cap)`, same access rule as the profile endpoint, headers `X-Sample-Rows` / `X-Sample-Truncated`. Error strings en+es added. Plan-specific dataset limits were not added: the cap is one global setting.
- **Bridge** (`apps/web/notebook-bridge/`: `protocol.js`, `bridge.js`, `boot.js`, plus `.d.ts`). Notebook side accepts a message only if `event.source === parent` AND `event.origin === appOrigin` (exact, wildcard refused at construction), versioned envelope, bounded id, whitelisted request types (`hello`, `load`, `export`, `add-file`), path/name regexes (no directories, no `..`), size caps. Each `load` wipes the drive first so a previous notebook's files and data are not readable by the next (hostile) one. App side (`src/notebooks/bridgeClient.ts`) accepts only `source === iframe window` and `origin === notebook origin`, only answers for ids it sent, validates the exported notebook (JSON, nbformat, cells, size) before use.
- **Web**: `NotebookEditor` page (route `.../notebooks/:notebookId`): sandboxed iframe (`allow-scripts allow-same-origin allow-downloads allow-modals allow-popups`, no top navigation, `referrerPolicy=no-referrer`), loading state, slow-load retry, offline and unsupported-browser messages, Save + autosave every 20 s with conflict dialog (keep mine / use saved / download), Add data dialog, Download .ipynb, privacy note with HelpTip, viewers read-only (no Save, no autosave, can still open and run). `Notebooks` list: in lite, Open goes to the editor, create offers templates (blank, Explore my dataset, Simple model, Chart; en/es), kernel select and session dialog hidden; the docker/local UI is unchanged when the backend is not lite. i18n en+es, help text updated.
- **Infra**: `infra/docker/Dockerfile.notebooks` (python build stage: pinned `jupyterlite-core` / `jupyterlite-pyodide-kernel`, Pyodide tarball self-hosted, pruned by `infra/notebooks/prune_pyodide.py` to numpy, pandas, scikit-learn, matplotlib, scipy + deps; bridge injected into `lab/index.html` by `inject_bridge.py`; build fails if the site exceeds 150 MB; runtime `nginxinc/nginx-unprivileged`). nginx template + CSP in `infra/notebooks/` (`frame-ancestors ${APP_ORIGIN}`, `default-src 'none'`, `connect-src 'self' data: blob:`, COOP/CORP, no-referrer, GET/HEAD only). `APP_ORIGIN` is required and validated at container start. Compose service `notebooks`, Caddy host block, api env passthrough.
- ADR + release notes appended (docs/revamp).

## Tests

- API: `test_notebooks_lite.py` (10: config, origin validation, prod guard, coded session errors, conflicts, size, data sample caps, 404), `test_notebooks_infra.py` (4: prune, inject, CSP template). Also green: `test_error_codes`, `test_session33_notebooks`, `test_open_signup`. Ruff clean on touched files.
- Web (vpsci, tsc + eslint clean): `hostBridge.test.ts` (fake windows: wrong origin, wrong window, foreign/unversioned/unknown messages, bad paths/names, wipe-on-load, export, add-file), `bridgeClient.test.ts` (wrong origin/window, unknown ids, error mapping, notebook validation, dispose), `NotebookEditor.test.tsx` (12), `NotebooksLite.test.tsx` (3), existing Notebooks and i18n tests updated with an `authApi` mock. Full suite run result: see final message.

## NOT verified (no Docker here): read this before deploy

1. **Version pins are from memory**: `jupyterlite-core==0.5.1`, `jupyterlite-pyodide-kernel==0.5.2`, `PYODIDE_VERSION=0.27.2`. Check they exist and pair: `pip index versions jupyterlite-pyodide-kernel`; the kernel release notes name the Pyodide version it targets. Set `PYODIDE_SHA256` build arg to the published digest.
2. **`window.jupyterapp`**: boot.js relies on `"exposeAppInBrowser": true` in `infra/notebooks/jupyter-lite.json`. If the page never emits `ready`, open the notebook origin in a top-level tab, console: `window.jupyterapp`. Fallback is a tiny federated extension.
3. **CSP completeness**: load `https://notebooks.<domain>/lab/index.html` and check the console for CSP violations (workers, wasm, fonts). `unsafe-eval` is there on purpose; if Pyodide runs without it, drop it.
4. **Pyodide package names** in the lock (`ssl`, `openssl`, `sqlite3`, `pyodide-http`): the prune step exits non-zero on an unknown name; adjust `NOTEBOOK_PYODIDE_PACKAGES`. Size is asserted at build.
5. `?reset` on the iframe URL and `docmanager:open` / `docmanager:save` command ids are standard JupyterLab, untested against this build.

## Verification commands (on the VPS, repo checkout of this branch)

```
docker build -f infra/docker/Dockerfile.notebooks -t pycaret-notebooks:test .          # prints "notebook site: N MB"
docker run --rm -d --name nbtest -p 18080:8080 -e APP_ORIGIN=https://app.mlflow.es pycaret-notebooks:test
curl -sI localhost:18080/lab/index.html | grep -i -E "content-security|cross-origin|referrer"
curl -s localhost:18080/bridge/config.js          # globalThis.__PYCARET_APP_ORIGIN__ = 'https://app.mlflow.es';
curl -s localhost:18080/lab/index.html | grep bridge/boot.js
curl -sI localhost:18080/static/pyodide/pyodide.asm.wasm | grep -i content-type    # application/wasm
curl -s localhost:18080/static/pyodide/pyodide-lock.json | head -c 300
docker run --rm -e APP_ORIGIN='*' pycaret-notebooks:test ; echo $?                   # must exit 1
docker rm -f nbtest
docker image ls pycaret-notebooks:test        # image under 150 MB target
```
Browser check once deployed: sign in, create a notebook from "Explore my dataset", Add data, run cells; DevTools Network shows no request to a third-party host; an iframe loaded from another site gets blocked by `frame-ancestors`.

## Deploy steps

1. **DNS**: A (and AAAA if used) record `notebooks.mlflow.es` -> the VPS IP (same as app). Must be a different registrable origin from the app host (a sibling subdomain is fine; never the same host).
2. **.env** on the VPS:
   ```
   PYCARET_NOTEBOOK_DOMAIN=notebooks.mlflow.es
   PYCARET_NOTEBOOK_ORIGIN=https://notebooks.mlflow.es
   PYCARET_NOTEBOOK_BACKEND=lite
   ```
   (`PYCARET_APP_DOMAIN` already feeds the notebooks service's `APP_ORIGIN`.)
3. **Caddy**: the host block is already in `infra/docker/Caddyfile` (`{$PYCARET_NOTEBOOK_DOMAIN}` -> `notebooks:8080`); if the VPS keeps its own Caddyfile copy, add the same block. Caddy issues the certificate on first request.
4. **Compose**: `docker compose -f infra/docker/docker-compose.prod.yml up -d --build notebooks api caddy` (api restarts to pick up the env; the web image is rebuilt too: `web`).
5. Smoke: `curl -s https://app.mlflow.es/api/v1/auth/config` shows `notebook_backend":"lite"` and the origin; open a project's Notebooks page.
6. Rollback: unset `PYCARET_NOTEBOOK_BACKEND` (back to `local`), `up -d api`; saved notebooks stay as plain .ipynb in object storage.

## Behaviours worth knowing

- The notebook origin's IndexedDB is per browser and shared across tabs: two notebooks open at once on the same origin share one drive; the wipe on each load means the later tab erases the earlier tab's unsaved edits from the drive. Autosave (20 s) bounds the loss.
- Saves are check-then-write (not atomic); two writers in the same millisecond can both pass. Acceptable for a notebook, not a ledger.
- Datasets travel as CSV (first rows when above the cap); the user sees whether it was truncated.

## Fix round after the security review (feat/studio-v2-nblite, final a2efbcae)

Merged feat/studio-v2 first (one conflict in workspaces.i18n.test.tsx, resolved as the review said).

| Finding | Fix | Test |
|---|---|---|
| MF1 image build | Disproved by the controller (image built, sklearn and a plot ran). Install lines untouched. | - |
| MF2a popups/modals | Sandbox is now `allow-scripts allow-same-origin allow-downloads` | NotebookEditor.test: sandbox has no allow-popups / allow-modals |
| MF2b honest wording | privacyNote, HelpTip (data.notebook), addDataBody en+es; ADR section "What the isolation gives, and what it does not" | NotebookEditor.test: privacy note text |
| MF2c confirm before Add data | Inline warning + "Add anyway" / "Go back" (Dialog) when `created_by` or `last_modified_by` is another user. New nullable `notebooks.last_modified_by` (migration a7d3c9e1b5f2, parent f2a6d8c4b1e9 here; re-parented on int7), returned by notebook and content GET/PUT | NotebookEditor.test (created by other, edited by other, own notebook, Go back); test_content_names_who_wrote_it |
| MF3 mojibake | notebooks.py restored (18 lines), no BOM, diff vs studio-v2 only has intended lines. routes.ts: its 6 damaged lines and BOM are already in feat/studio-v2, so left alone | scan of every changed file (UTF-8 valid, no mojibake, no new BOM) |
| MF4 save limit vs nginx 8m | `notebook_max_bytes` default and maximum 7 MiB; sizes counted in UTF-8 bytes on both sides (API stores `ensure_ascii=False`); client pre-check and 413-without-code both show `errors:codes.notebook_too_large` (en/es) | test_default_save_limit_fits_the_proxy_body_limit, test_save_size_counts_utf8_bytes_not_escapes, NotebookEditor.test (too big, proxy 413), bridgeClient/hostBridge UTF-8 tests |
| S8 Use saved version | each push loads under a new name (`notebook-N.ipynb`), export/save use that path | NotebookEditor.test "Use saved version" + hostBridge fresh-name test |
| S10 repeated ready | only the first `ready` per frame load pushes | NotebookEditor.test one push per frame |
| S7 notebook-sample | per-user rate limit (`rate_limit_notebook_sample`, 20/600 s), oversized CSV cut by rows before parsing, database sources use bounded `introspect` (5000 rows), never `read_full`; access unchanged (same as profile) | test_data_sample_is_rate_limited_per_user, ..._big_csv_is_cut_before_parsing_it_whole, ..._remote_source_is_not_read_whole |
| S5 ingress blast radius | repo compose caddy depends on notebooks with `service_started` | test_ingress_does_not_wait_for_notebooks_to_be_healthy |
| Nit APP_ORIGIN newline | 05-check-app-origin.sh refuses a newline or CR | test_app_origin_check_* (runs the script) |
| Nit size mismatch | UTF-8 sizing (above); ADR says 220 MB site cap like the Dockerfile | covered above |

Remaining, not done (per ruling): image digests, hashed/locked transitive Python packages (finding 6), per-user notebook count/storage quota, sibling-subdomain cookie tossing (use `__Host-` cookies or another registrable domain), `/static/` cache of one day.

### Totals (final commit a2efbcae)
- pytest on the VPS: test_notebooks_lite 16, test_notebooks_infra 7, test_session33_notebooks 4 (+1 skipped), test_error_codes 7, test_migration_text_revisions 4, test_open_signup 18 = 56 passed, 1 skipped, 0 failed.
- web (vpsci ALL, commit cdc05c7a, identical apps/web to a2efbcae): tsc 0, eslint 0 warnings, 184 files / 1692 tests passed. A rerun on a2efbcae was pending when this was written (see final message).

### Not verified
Nothing run in a real browser: the sandbox without popups/modals against the real JupyterLab, the fresh-name load (`docmanager:open` of a new path and `close-other-tabs`; a dirty old tab could ask to save), `ready`-once behaviour with the real page. Migration run on Postgres not done (SQLite batch only). Exfiltration by code in a notebook is reduced by wording and confirmation, not blocked.

### Publish steps (production layout, same as the review, do not skip the migration)
1. DNS (owner): A record `notebooks.mlflow.es` -> 179.236.228.223.
2. Build the image on the VPS from this branch: `docker build -f infra/docker/Dockerfile.notebooks -t pycaret-notebooks:rc-<sha> .` (outbound github.com and pypi.org).
3. `/opt/mlflow-es/compose.yml`: service `notebooks` with that image, `APP_ORIGIN=https://app.mlflow.es`, no published ports, `cap_drop: ALL`, `no-new-privileges`, healthcheck `:8080/healthz`, on network `mlflow-edge` with alias `mlflow-notebooks`.
4. `/opt/mlflow-es/.env`: `PYCARET_NOTEBOOK_BACKEND=lite`, `PYCARET_NOTEBOOK_ORIGIN=https://notebooks.mlflow.es`; pass both through the `api` service. Rebuild api and web from the same commit and run the migration (`last_modified_by`; alembic head after int7 merge).
5. Caddy (`/opt/workforceai/caddy/mlflow.caddy`, owner approves): `notebooks.mlflow.es { encode zstd gzip; reverse_proxy mlflow-notebooks:8080 }`, reload; no headers there.
6. Smoke: `curl -sI https://notebooks.mlflow.es/lab/index.html` (CSP frame-ancestors https://app.mlflow.es), `/api/v1/auth/config` shows lite and the origin (max bytes 7340032), open a notebook, save, Add data, no CSP violations in DevTools. Rollback: unset `PYCARET_NOTEBOOK_BACKEND`, `./dc.sh up -d api`.

- Update: web rerun (vpsci ALL) on final a2efbcae finished: tsc 0, eslint 0, 184 files / 1692 tests passed.

## Production bug round (nb-prod-bug.md), final commit 767bf840

- Changes: export now reads the open document's in-memory model (`readNotebook` in boot.js/bridge.js) and no longer calls `docmanager:save` (that call is what raised "Cannot Save - Document is read-only"); `docmanager:save` plus a drive read stays only as a fallback when the document is not open. Every push, the first included, loads under `notebook-N.ipynb` (the first push used `notebook.ipynb` by design, which looked like a bug). Tests: hostBridge "exports the open document model without saving it", NotebookEditor push-path tests.
- vpsci ALL on 767bf840: tsc 0, eslint 0, 184 files / 1693 tests passed (one earlier run had a single failure in PipelineStudio.steps.test.tsx, a file this branch does not touch; the rerun passed).
- NOT PROVEN in a browser: the root cause of `TypeError l.slice(...).reduce is not a function` (thrown on the notebook side inside JupyterLite, not in our code) was not found; the export change removes the save that coincided with it, nothing more is claimed. The cells-without-outputs symptom was not diagnosed.
- Proof rig written, not run by me (no images of this commit exist on the VPS and I may not build): `qa-rig/nb-e2e.mjs` + `vpsqa-nb.sh`.
  Command: `bash LEDGER/vpsqa-nb.sh nbe2e <pycaret-api image> <pycaret-web image> <mlflow-notebooks image> <local out dir>` with the three images built from 767bf840 (api and web need this branch's code: notebook-sample, last_modified_by, new config; notebooks image from infra/docker/Dockerfile.notebooks). Exit 1 and `FAIL` lines name what broke; screenshots and bridge messages land in the out dir.
