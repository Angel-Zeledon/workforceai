# Security review: public prediction form (feat/studio-v2-pubform)

Reviewer: independent, read-only (static review of `git diff main...HEAD`; no tests run, no live site, no SSH).
Paths are relative to `.worktrees/sv2-pubform/`. API = `services/api/pycaret_server/`.

## Verdict: CHANGES (1 must-fix, 9 should-fix)

The page itself is well built: server-rendered, every editor and visitor string passes `clean_text` + `html.escape`, strict CSP, hash-only token, session-only creation. The one real hole is on the JSON twin of the public POST, which is outside the 64 KB cap that protects `/f/`.

## Must-fix

### M1. Unauthenticated JSON predict parses up to 8 MB before any rate limit
- `infra/docker/nginx.ui.conf:29` (server-level `client_max_body_size 8m`); the `location ~ ^/api/v1/public/(shares|forms)/` block (lines 43-56) sets no cap. Only `/f/` got `64k` (line 166).
- `API/api/public_forms.py:728-749`: `body: Answers` is parsed and validated by FastAPI before the handler runs, so `_view_guard` (735) and `find_live_form` (736) come after the parse. The token is not even checked first.
- Exploit: `curl -X POST -H 'content-type: application/json' --data-binary @8MB.json https://host/api/v1/public/forms/anything/predict` in a loop from one IP. Each request costs 8 MB of upload, JSON parse and Pydantic validation (and `RequestHygieneMiddleware` scans JSON bodies), returns 404/422, and is never counted. Deep nesting (`{"values":{"a":[[[[...`) can also hit RecursionError, an unhandled 500. On a small shared VPS this starves everything else.
- Fix: give that location `client_max_body_size 64k` (or split forms from shares), and/or reuse `_read_capped` (`public_forms.py:500`) as a dependency for the JSON route and run the view guard first (rate limit before body parse).

## Should-fix

### S1. Training categories are published at creation with no review or suppression
- `API/pubform/schema.py:139-142` publishes every distinct value of any non-numeric input with up to 50 uniques (`MAX_OPTIONS`), regardless of dataset size; `public_forms.py:355-365` creates the form with `enabled=True` and returns the link in the same call.
- Exploit: a 30-row dataset with a `customer_name`/`city`/`employer` column becomes a `<select>` listing all 30 names to anyone with the link. A 40k-row table with one rare category (a single patient diagnosis, one VIP) leaks it as an option. Options are also sorted by frequency (`value_counts`, line 141), so the order reveals popularity ranking.
- Fix: suppress categories with count < k (e.g. 5) and fall back to `text` when `nunique/len(df)` is high; sort options alphabetically; create the form disabled (or show a preview of the options before enabling).

### S2. Per-IP predict limit is per form, not global
- `public_forms.py:649-655`: scope `form:predict:{form.id}` with subject = ip, so one IP gets 10/min per form. Many forms (25 per workspace, open sign-up means many workspaces) multiply that. Add a global per-IP scope (e.g. `form:predict:ip`).
- Related: the in-memory limiter evicts the oldest keys at 10,000 (`ratelimit.py:231,276`). With IPv6 /64 rotation or many IPs, `form:predict:all:<form.id>` (public_forms.py:656) and the miss counters can be evicted. Redis in prod avoids this; confirm `PYCARET_RUNS_BACKEND=redis` there. The monthly cap is the real backstop.

### S3. Overflow in number coercion gives an unauthenticated 500
- `API/pubform/schema.py:213`: `float(raw)` with a JSON int such as `10**400` raises OverflowError (not `FieldError`). `validate_input` is called outside the try block (`public_forms.py:679`). Exploit: `{"values":{"f0":1000...000}}` (400 digits) gives a 500 and a `log.error` per request. Same at `apply_edits` for `default`. Fix: catch `(OverflowError, ValueError)` in `coerce` or compare the int before converting.

### S4. Monthly cap check is not atomic; the free-plan cap is easy to burn
- Check at `public_forms.py:671-678`, increment only after predict at 692. Overshoot is bounded by in-flight requests (about the thread pool, ~40 per process), not exploitable beyond that. Failed predictions (400) are not counted, so they cost CPU uncapped (bounded only by rate limits).
- Griefing: free cap is 300/month (`config.py`), per-IP rate 10/min, so one visitor burns the whole workspace month in 30 minutes. Consider a per-IP daily budget or reserve part of the cap per IP. Optional: reserve the slot with a conditional `UPDATE ... WHERE count < cap` before predicting and release on failure.

### S5. API keys can still publish and change a form
- `API/auth/scopes.py:90-91` marks only `POST .../form` and `POST .../form/rotate` as session-only. `PATCH .../form` (`enabled: true`, title, description, labels) and `PUT .../form/logo` accept an API key with write scope. Exploit: a leaked key re-enables a form a human disabled and rewrites its public text. Add PATCH (at least `enabled`/texts) and PUT logo to `SESSION_ONLY`, or refuse `enabled=true` for keys.
- Also `patch_form` does not call `_require_ready` or `_manage_limit`.

### S6. No abuse path for content hosted on the product domain
- Any free account can publish arbitrary title/description/labels on `/f/<token>` under the product's own domain (page.py:271-299), with footer "Made with mlflow". There is no "Report this form" link. Free-text fields are not stored, so no credential harvest, but scam or brand-abuse text is possible. Add a report link (mailto) and an operator kill switch (superuser disable).

### S7. Logo is only magic-byte checked
- `public_forms.py:541-551` accepts PNG/JPEG/WebP by header only; no decode, no dimension cap. Exploit: a 190 KB PNG that declares 60000x60000 pixels makes every visitor's browser allocate a huge decode buffer (the CSS `max-height` does not help). SVG is correctly refused, `nosniff` + CSP `default-src 'none'` + `Content-Type` from a fixed allow-list make HTML polyglots inert, and EXIF is kept (editor's own metadata). Fix: decode with Pillow, cap pixels (e.g. 2000x2000), re-encode (strips metadata).
- No SSRF: there is no remote logo fetch anywhere (upload only). Good.

### S8. Page view loads the logo blob and full row
- `find_live_form` (public_forms.py:593) selects the whole `PublicForm` row, including `logo` (up to 200 KB), on every GET/POST/JSON call; `Cache-Control: no-store` also makes each visitor refetch the logo. At 120 views/min/IP that is 24 MB/min/IP of DB reads. Use `deferred(PublicForm.logo)` and load it only in the logo route; allow `private, max-age=300` for the logo (token-keyed URL, rotation changes it).

### S9. Defaults leak internals
- Title defaults to the pipeline name (`public_forms.py:353`) and labels default to the raw column name (`schema.py:112`, `humanize`). An editor who does not rename publishes e.g. `churn_xgb_v3` and `cust_ssn_flag`. Numeric `range` errors (`schema.py:216`) let a visitor binary-search the training min/max (about +/- 10 spans). Consider a neutral default title and mention in the editor UI.

### S10. Misc hardening
- `page.py:180,191` uses `f['key']` unescaped in `id=`; safe today (keys are server-made `f<n>`), escape for defense in depth.
- `_logo_body` is declared before `user` in `put_logo` (public_forms.py:535), so up to 200 KB is read before authentication runs.
- `_deployment` returns 404 for a missing id and 403 for another workspace's id (public_forms.py:115-119, `_require_access`): a deployment-id existence oracle (UUIDs, negligible).
- A form outlives its creator (created_by SET NULL, no `_creator_still_in` check like shares). Workspace-owned, so acceptable; document it.
- If SQLite FK enforcement is off, deleting a deployment leaves an orphan form that answers `form_unavailable` and cannot be deleted by an editor.

## Checked and fine (evidence)

| Area | Result |
|---|---|
| Token entropy | `secrets.token_urlsafe(32)` = 256 bits (`shares.py:59,71`). |
| Hashing / lookup | SHA-256 only stored, unique index on `token_hash` (`models.py` PublicForm, migration line ~66). Lookup is a DB equality on a hash of a 256-bit secret, so no useful timing channel; format mismatch returns early before DB, which reveals only the regex. `TOKEN_RE` `$` admits a trailing newline but it just hashes differently. |
| Enumeration | Unknown, disabled, rotated, sharing-off: same 404 page/JSON (`public_forms.py:710-717`, `785-787`); misses limited 20 per 10 min per IP (config) in addition to 120 views/min. |
| Rotation / delete | `token_hash` overwritten in the same commit (479-482); delete removes the row; `no-store`, no proxy cache in nginx. Old link 404s at once. |
| Sharing switch | Re-checked per request (`find_live_form` 596) and `put_sharing_settings` sets `enabled=False` for all forms (`shares.py:421-426`). Note: re-enabling sharing does not re-enable forms (intended). |
| XSS / HTML injection | Title, description, labels, help, choice labels, option values, decision text, predicted class, echoed values, error texts: all through `esc()` = `clean_text` (strips Cc/Cf/Cs/Co/Cn/Zl/Zp, so bidi overrides and newlines go) + `html.escape(quote=True)`; all attributes double-quoted; `lang` from an allow-list; error codes mapped via fixed dict. No JS. No XSS found. |
| CSP and headers | `default-src 'none'; img-src 'self'; style-src 'sha256-..' ; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`, `Referrer-Policy: no-referrer` header plus meta, footer link `noreferrer`, `X-Frame-Options: DENY`, `nosniff`, `CORP same-origin`, `no-store` (`public_forms.py:576-586`, `page.py:57-61`). Style hash is computed from the exact CSS string. nginx `/f/` adds none that would weaken it. The 429 from `_view_guard` on `/f/` is JSON without these headers (harmless). |
| SSRF | No URL fetch of any kind (no remote logo, no webhooks). |
| CSRF | Editor routes use bearer auth (no auth cookies in the app; `grep set_cookie` only the Google state cookie), so CSRF does not apply. Public POST has no cookies (nginx strips Cookie/Authorization), no authority to abuse; a cross-site auto-POST only spends the victim's IP quota. Not needed. |
| Validation | Number: finite check, bounds, 40-char limit, bool refused (`schema.py:199-222`); NaN/inf strings rejected, JSON `1e999`/NaN become null via RequestHygiene then "required". Dates: 10 chars, year 1900-2100. Choice must match an option. Text 100 chars. Page body 32 KB read with a streaming cap (`public_forms.py:500-512`) plus nginx 64k; 200 fields; keys cut to 40, values to 600. Hidden or unknown keys are errors, hidden fields always take the editor's default (`schema.py:271-279`), so a visitor cannot override them. |
| Cost per POST | One batch call of 1 + visible fields (max 80 + 1 rows) (`explain.py:58-64`), not one call per field. Rate limits per IP and per form run before validation and prediction. |
| AuthZ editor routes | create/patch/rotate/delete/logo need `require_workspace_writer` on the deployment's workspace (viewers and service accounts refused, other workspaces 403); GET allows any member and never returns the token. Demo: create, patch, rotate, logo restricted (`demo.py`); delete is allowed (harmless). |
| Logs | nginx `/f/` and public forms API: `access_log off`, `error_log /dev/null emerg`; audit skips `/f/` and `/api/v1/public/forms`; log redaction filter covers `/f/` and public forms paths (`redact.py`) and `request_errors` redacts paths. Failure log lines carry the deployment id only, not answers. |
| Errors | Prediction failures return a fixed message (`public_forms.py:685-691`); no stack traces; generic 500 handler gives a reference only. |

## To verify outside this diff
- Outer Caddy for the real host (`mlflow.es` ingress) must not enable access logs; the repo template has none, the production Caddyfile was not reviewed.
- `PYCARET_FORWARDED_FOR_HOPS=2` matches the real chain (caddy + web nginx) so the per-IP limits key on the true client.
- Redis backend active in production (limiter state shared and not evictable).
