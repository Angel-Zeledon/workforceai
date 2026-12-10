# Task UPLOADAUTH report (branch feat/studio-v2-uploadauth, worktree sv2-uploadauth)

## Built
- `services/api/pycaret_server/upload_gate.py`: pure ASGI `UploadGateMiddleware`. For POST/PUT/PATCH under /api/v1/ with content type multipart/form-data, application/x-www-form-urlencoded or application/octet-stream, it checks credentials from headers before reading any body byte (valid access JWT: signature/exp/typ/token_version/active user/verified; or API key via `_resolve_api_key(touch=False)`: exists/not revoked/not expired/user active). Failure: the dependency's coded 401 + `Connection: close`, body untouched. Then Content-Length vs per-route cap: 413 `upload_exceeds_value_mb_cap` (existing code, no new strings). Caps: data-source uploads 64 MB+1, batch `batch_max_upload_bytes`+1, admin restore `restore_max_bytes`+1, everything else 8 MB (= nginx default).
- Wired in `app.py` outside the audit log (which buffered every mutating body, uploads included, before auth: second leak closed) and the routes. Nothing cached; dependencies untouched (defence in depth).
- Explicit public allowlist `PUBLIC_BODY_ROUTES`: auth/, setup/, public/, academy/, billing webhooks, external-deployment ingest, deployment and alias predict.
- `auth/deps.py`: `_resolve_api_key(..., touch=False)` for a read-only check.
- Bug fix found on the way: `request_hygiene._refuse` passed `None` to `api_error_handler` (AttributeError on NUL-in-URL); now a real Request.

## Tests (VPS)
- test_upload_gate.py (new): 20 passed. Covers per-route unauthenticated refusal with 0 bytes read (parametrised over every File/Form route), invalid/expired/revoked/wrong-type token, bad API keys, valid token and valid key uploads (streaming data-source upload works), public routes still work, Content-Length 413 before reading, default cap, auth before size, JSON untouched, route audit (every File/Form route gated or in an empty allowlist).
- test_public_api 625 passed; test_error_codes 7 passed (after renaming a helper that collided with the scanner); data_sources_uploads_api 12, security_upload_workspace 16, security_file_handling 16, batch_predictions 17, backup_restore 23, upload_normalize 10, careless_requests 19, data_import_api 44: all passed.
- test_external_deployments: 19 passed, 1 failed (`test_non_finite_values_reject_only_that_record`, JSON NaN ingest; the hygiene middleware turns NaN into null). Not in the gate's path (JSON, allowlisted); I did not run it on the base commit, so "pre-existing" is likely but unverified.
- vpsci not run (no web change).

## Owner notes
- Unauthenticated upload attempts no longer create audit_logs rows (they are refused before the audit middleware).
- Refusals come from outside the global CORS middleware: fine for same-origin via nginx; a cross-origin browser dev setup would see them without CORS headers.
- nginx still buffers request bodies up to its cap (70 MB/8 MB) before proxying; consider `proxy_request_buffering off` on upload locations so the 401 also saves nginx's temp disk. Not changed (infra out of scope).
- Chunked bodies without Content-Length are not size-counted by the gate (only authenticated callers reach the app; app caps still apply).
