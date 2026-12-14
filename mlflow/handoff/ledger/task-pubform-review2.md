# Security review round 2: public prediction form (feat/studio-v2-pubform @ 725940a8)

Reviewer: independent, read-only (static review of `git diff main...HEAD`; no tests run, no SSH, no live site). API = `services/api/pycaret_server/`, paths relative to `.worktrees/sv2-pubform/`. The fix report was not trusted; every item was re-read in code.

## Verdict: APPROVE (0 must-fix, 6 should-fix, 2 merge notes)

The first-round hole (M1) is closed and the fixes did not introduce an exploitable problem. What is left is one small unauthenticated 500, hardening and operator ergonomics.

## First-round items

| Item | Status | Evidence |
|---|---|---|
| M1 JSON predict parsed 8 MB before limits | FIXED | `API/api/public_forms.py:890-899`: `_lookup` (view guard, then token, then miss counter) runs before `_read_capped(request, 32_000)`; the route declares no body model, so FastAPI parses nothing. nginx `infra/docker/nginx.ui.conf:44-45` caps `/api/v1/public/(shares\|forms)/` at 64k. Content-Length is checked up front and chunked bodies are counted (`:553-565`). |
| S1 categories published | FIXED | `API/pubform/schema.py:125-137`: categories seen fewer than 5 times dropped (`form_min_category_count`), distinct/rows ratio over 0.5 or over `MAX_OPTIONS` or nothing kept becomes `text`, options sorted alphabetically. Form is created `enabled=False` (`public_forms.py:404`) and only the PATCH publish step turns it on. |
| S2 per-IP limit per form | FIXED | `public_forms.py:768-772`: per-IP global per minute (30), per-IP per day (150), per-IP per form (10), per form (120/min) and per form per day (200). Limits run before validation and prediction. (In-memory eviction caveat unchanged, see S-6.) |
| S3 overflow gives 500 | FIXED | `schema.py:195-205` wraps `_coerce`: `OverflowError` becomes `FieldError("range")`; ints over 1e15 refused before `float()` (`:208`); `apply_edits` goes through `coerce` (`:317`). JSON ints of 4300+ digits raise `ValueError` inside `json.loads` and become a coded 400 (`public_forms.py:845`). |
| S4 monthly cap not atomic | FIXED (grief remains, accepted) | `public_forms.py:104-135` conditional `UPDATE ... WHERE count < cap`, slot committed before predicting, give-back at `:797`. See "Cap and give-back analysis". Cap burn by a few IPs is still possible (150/day/IP vs 300/month on free). |
| S5 API keys can manage forms | FIXED | `auth/scopes.py:92-97`: POST, rotate, PATCH, DELETE form and PUT/DELETE logo are SESSION_ONLY. |
| S6 no abuse path | FIXED (operator flow is clumsy, see S-5) | Report link at `pubform/page.py:308-312` (mailto names the form id, never the token); kill switch `public_forms.py:683-686,698`. |
| S7 logo magic bytes only | FIXED | `public_forms.py:568-610`, see "Logo pipeline". |
| S8 blob loaded on every view / no-store logo | FIXED | `db/models.py` `logo` is `deferred=True`; the blob is read only at `public_forms.py:1003`; ETag plus versioned URL. |
| S9 defaults leak internals | MOSTLY FIXED | Default title is now neutral (`public_forms.py:72,405`); numeric bounds are ±1000 spans (`schema.py:129-133`) so the min/max probe is useless. Default labels are still `humanize(column)` (`schema.py:112`); the editor now has a publish step that shows them, which is acceptable. |
| S10a `f['key']` unescaped | FIXED | `pubform/page.py:183,300,303` use `esc()`. |
| S10b logo body read before auth | FIXED | `public_forms.py:637` resolves `_own_form` (session, role) before reading the body. |
| S10c deployment-id oracle | FIXED | `_deployment` returns the same 404 for missing and foreign (`:151-161`). |
| S10d form outlives creator | FIXED | `find_live_form` calls `_creator_still_in` (`:702`); publish and rotate set `created_by` to the acting editor (`:460,532`); `created_by` NULL means dead. |
| S10e orphan form on deployment delete | FIXED | `api/deployments.py` deletes the form row explicitly before the deployment. |

## New problems from the fixes (none must-fix)

### Hand-written JSON parsing (`public_forms.py:830-852`)
- Depth: a 32 KB `[[[[...` body raises `RecursionError`, caught (`:845`) and answered 400. A nested list below the recursion limit reaches `coerce`, whose `str(raw)` can also raise `RecursionError`, and that is caught in `coerce` (`schema.py:203`). OK.
- Duplicate keys: last wins, no effect (one key, one value). Top-level duplicate `values` is also last-wins. OK.
- Unicode escapes: lone surrogates (`\ud800`) in values go through `clean_text`, which strips Cs. In keys, only `str(k)[:40]` is echoed in the 422 body, rendered with `SafeJSONResponse`. OK (I did not read that class; if it is not surrogate-safe this is a 500, not a leak).
- Huge numbers: `1e999` becomes `inf` and is refused by `isfinite`; `NaN`/`Infinity` refused by `parse_constant`; 10^400 as int refused by the 1e15 check. OK.
- Memory: 32 KB cap, 200 keys. OK.
- The route is now exempt from `RequestHygieneMiddleware` (`request_hygiene.py:30-32`, `_WEBHOOK`), which is deliberate and good (no body buffering, no re-encode). The NUL and surrogate protections that middleware gave are replaced by `clean_text` on text answers; choices must match an option. Verified.
- No content-type check on the JSON route: a cross-site `text/plain` POST is a "simple request" and works. Impact: only burns the victim's IP quota (no cookies, no CORS read). Low.

### Cap and give-back analysis
- Reserve: one conditional UPDATE, committed, so concurrent requests see it; first-of-month row creation uses a savepoint plus IntegrityError fallback to the same conditional UPDATE. No overshoot beyond the cap. `cap < 1` with no row returns False (no row created). Unlimited plan creates the row. Correct.
- Give-back happens in exactly one place (`:797`), only after a reserve that succeeded, and `count > 0` guards negatives. No double give-back. Two small leaks, both harmless: (1) month rollover between reserve and release decrements the new month's row (guarded by `> 0`); (2) if the post-predict `UPDATE public_forms` or its commit fails (`:803-808`), the slot stays consumed and the visitor gets a 500. Not exploitable.
- Race on the in-memory session: `form` is expired by the commit in `_reserve_usage` and re-read lazily (no deferred logo load). Fine.

### Per-IP limits and forwarded-for
- Limits are keyed by `client_ip` (`ratelimit.py:315-331`): the entry `hops` from the right, IPv6 collapsed to /64, fallback to the socket peer when the header is short or not an IP. Spoofing a prefix (`X-Forwarded-For: 1.2.3.4`) cannot work with 2 trusted hops: Caddy appends the real client, nginx appends Caddy (`nginx.ui.conf:54` and `/f/` block `:164`), so `parts[-2]` is the address Caddy saw. The client controls only entries to the left. Repo prod compose sets `TRUST_FORWARDED_FOR=true`, `HOPS=2` (`infra/docker/docker-compose.prod.yml:110-111`); the VPS `/opt/mlflow-es/compose.yml` is a separate file and must carry the same two lines.
- If trust is off or hops is 1 in production: every visitor shares the nginx container address, so the new global per-IP limits (30/min, 150/day) become 30 predictions/min and 150/day for the whole world on all forms. If hops is 2 but only one proxy actually stands in front, `parts[-2]` is client-controlled and the per-IP limits can be bypassed. Both are deployment checks, not code bugs.
- Availability by quota: `form_daily_cap` 200/form/day and the free monthly 300 can be exhausted by 2 IPs. Accepted trade-off; mention to the owner.

### Pillow logo pipeline (`public_forms.py:568-610`)
- Decompression bomb: dimensions are read from the header and refused over 1,048,576 pixels before `img.load()`; `DecompressionBombError` is also mapped. File is at most 200 KB. OK.
- Format allowlist: the content type must be PNG/JPEG/WebP and the decoded `img.format` must equal it. SVG, GIF, TIFF, EPS and the rest fail. Gap: `Image.open` is called without `formats=[expected]`, so Pillow tries every plugin's header parser first (EPS and others) before the format check. Nothing is loaded for them, so no ghostscript run, but pin `formats=` for defence in depth (S-3).
- Animated images: `load()` and `convert("RGBA")` take the first frame; APNG and animated WebP are flattened. OK.
- EXIF orientation is not applied (no `exif_transpose`): a phone photo can appear rotated. Cosmetic; metadata (EXIF, ICC, text chunks) is fully dropped because the output is a fresh image. Good for privacy.
- Dependency: `pyproject.toml` pins `pillow>=10`, which allows 10.0.0 (libwebp CVE-2023-4863 fixed in 10.0.1). Raise the floor (S-4).

### Logo route caching (`public_forms.py:985-1006`)
- The route calls `_lookup` first (guard, token, enabled, not killed, sharing on, owner in). Disabled, deleted, rotated, killed, sharing-off and owner-left forms get a 404 with `no-store`; the 304 path is also behind `_lookup`, so an ETag alone proves nothing. The ETag is 64 bits of the sha256 of the re-encoded PNG and is already public on the page (`?v=`), so no leak.
- `private, max-age=31536000, immutable` applies only when `?v` equals the current ETag; the response bytes never depend on `v`, so there is nothing to poison, and `private` keeps shared caches out. nginx has no proxy cache. Residual: a visitor's browser keeps the logo for a year after the form is killed; invisible, since the page itself is `no-store` 404.
- `If-None-Match` is an exact string compare (no `W/` or lists): worst case a full 200 instead of 304.

### Kill switch and owner-leaves
- `PYCARET_FORM_DISABLED_IDS` is checked in `find_live_form`, which gates the page, POST, logo and both JSON routes. Works, but needs a restart and the operator must map a reported URL to a form id by hashing the token in the DB; the report mail carries the id, which helps (S-5).
- Owner-leaves is checked per request and covers deactivated users, removed members and `created_by` NULL; superusers pass. A creator demoted from editor to viewer still keeps the form alive (same as shares). Low.

### Rendering editor and visitor text
All text still goes through `esc()` (`clean_text` plus `html.escape`); labels, help, title, description, option values, decision text, echoed values, error codes (fixed dict). Report link is built with `esc` and `%20`. The web editor renders option values and labels through React, and the diff has no `dangerouslySetInnerHTML`/`innerHTML`. No XSS found.

### Interaction with main's upload gate (`upload_gate.py` on main)
- The gate only acts on `/api/v1/` paths with multipart, urlencoded or octet-stream bodies.
- `POST /f/<token>` (urlencoded): path is not under `/api/v1/`, so it is never gated. It keeps working with no change.
- Public JSON predict `POST /api/v1/public/forms/<token>/predict`: JSON content type is not gated, and the path also matches the existing allowlist `^/api/v1/public/`. Works.
- `PUT /api/v1/deployments/<id>/form/logo` sends `image/png|jpeg|webp`, not in `GATED_CONTENT_TYPES`, so the gate does not apply; the route authenticates first (`:637`) and then reads at most 200 KB, so nothing is read before auth. If anyone sends it as `application/octet-stream` the gate demands credentials first (fine).
- No route in the diff takes `File`/`Form`, so main's test that walks such routes will not trip. Not run here.
- Merge note 1: the migration `20261130_1000_c5f1a8d3e7b9_public_forms.py` has `down_revision = "b3e7c1a9d5f2"`; main has since added migrations (challengers `c1d2e3f4a5b6`, trial decisions, fairness and more). The branch must be re-chained onto main's single head or Alembic will refuse to start with multiple heads. Verify with `alembic heads` after merging.
- Merge note 2: `uv.lock` must be refreshed for the new `pillow` requirement if it is not already locked.

## Should-fix

- S-1 `API/api/public_forms.py:913`: `parse_qs(..., max_num_fields=200)` raises `ValueError` on 201 or more fields, and `_page_values` is called outside any try (`:960`). Exploit (needs a live token): `curl -d 'a=&a=&...'` with 201 pairs to `/f/<token>` gives an unhandled 500 and a logged traceback. Catch `ValueError` and answer 413 or an empty-values 422.
- S-2 `public_forms.py:883-899`: require `Content-Type: application/json` on the JSON predict route so a cross-site page cannot fire it as a simple `text/plain` POST that spends a victim's IP quota (and a shared NAT's).
- S-3 `public_forms.py:582`: `Image.open(io.BytesIO(data), formats=[expected])`.
- S-4 `services/api/pyproject.toml`: `pillow>=10.0.1` (better `>=11`).
- S-5 Kill switch (`public_forms.py:683`): env plus restart, and the operator must hash the token to find the id. Add a DB flag or a superuser-only endpoint, or at least a CLI `pycaret-server form disable <url|id>`; document the runbook in OPERATIONS.md.
- S-6 Deployment checks (no code): production `/opt/mlflow-es/compose.yml` must have `PYCARET_TRUST_FORWARDED_FOR=true` and `PYCARET_FORWARDED_FOR_HOPS=2`, Redis limiter backend active (in-memory evicts at 10,000 keys), and the outer Caddy block for `app.mlflow.es` must not log `/f/` or `/api/v1/public/forms/` (not reviewed).

## Checked and unchanged from round 1
Token entropy and hashing, uniform 404s plus miss limiter, rotation and delete, sharing switch (forms are now disabled when workspace sharing is turned off, `shares.py:421-426`), CSP and headers, CSRF (not applicable), SSRF (none), log and audit redaction (`/f/` and public forms added to `redact.py` and `audit.py`), fixed error messages.
