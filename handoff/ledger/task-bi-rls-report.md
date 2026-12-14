# Task report: viewer row security + embedding (`feat/studio-v2-bi-rls`)

Worktree `.worktrees/sv2-bi-rls`. Merged `feat/studio-v2-int21` first (one conflict in `serving.py`, resolved by keeping
the artifact-integrity check AND the `_loads` joblib fallback). Migration `c4e8a2d6f0b7` (down `a8c2e4f6b1d3`, unchanged).

## What was built
- `pycaret_server/bi_security/` : `rowsec.py` (Viewer, policies resolve, `secure_frame`, `secure_sql`, `guard_raw_access`),
  `embed.py` (signed tokens, origin check, CSP `frame-ancestors`), `service.py` (validation, caps).
- Enforcement INSIDE the executor: `ask_data.executor.Prepared.needs_security` is set when a data-source frame is loaded;
  `executor.restrict(prepared, row_security)` clears it; `execute()` and `column_facts()` raise if it is still set, so a
  caller that forgets the seam fails closed. A plan cannot carry its own rule (`validate_plan` rejects unknown keys).
  Filters, groups, counts, schema facts (min/max/samples/distinct) and the LLM prompt only see allowed rows. The schema
  cache is keyed by the viewer's filter fingerprint.
- Closed: protected target + no matching rule -> 403 `rls_no_policy`; matching rules without a usable value ->
  `rls_attribute_missing` (also `eq` with several values); policy column not in the data -> `rls_column_missing`.
  Rules are OR-additive. Enforced principals: roles viewer / service_account / annotator, embed tokens, and any member
  previewed via "view as". Superusers, owners, admins and editor roles bypass.
- Raw-read paths (`_require_profile_access(..., raw=True)` default: profile, data doctor, dataval, notebooks) refuse
  enforced viewers on a protected source (`rls_raw_access_denied`). Ask-data passes `raw=False`.
- View as: `view_as=<user>` on `/data-sources/{id}/ask/schema|run` (admin only, not stored in history) and
  `POST /workspaces/{ws}/rls/preview` (refusal is returned as `allowed:false, code`).
- Embed: tokens `v1.<claims>.<HMAC-SHA256>` (key from `jwt_secret`, label `embed-v1`), kinds `data_source` and
  `dashboard` (opaque id, for the dashboards branch). Checked in order: format, signature, expiry, row alive / not
  revoked, creator still active in the workspace, Origin/Referer vs allowed origins (own-host calls pass). Responses carry
  `frame-ancestors <origins>`, `no-store`, `no-referrer`, no cookies. Attributes come only from the signed claims.

## Routes (tag `bi-security`; all workspace scoped; demo writes blocked in `demo.RESTRICTED_ROUTES`)
Admin: `GET|POST /workspaces/{ws}/rls/policies`, `PATCH|DELETE /rls/policies/{id}`, `GET /workspaces/{ws}/rls/attributes`,
`PUT /workspaces/{ws}/rls/attributes/{user}`, `POST /workspaces/{ws}/rls/preview`. Any member: `GET /workspaces/{ws}/rls/me`.
Editors+: `POST|GET /workspaces/{ws}/embed-tokens`, `DELETE .../{id}` (creator or admin).
Public: `GET /api/v1/public/embed/{token}/check`, `GET .../ask/schema`, `POST .../ask/run` (rate limited like share links;
token redacted in logs, skipped in the audit log).

## The call other branches must make (analyst-sql / dash / pivot / reports / ask-data)
```python
from pycaret_server import bi_security
viewer = bi_security.viewer_for(db, user, workspace_id)            # signed-in user
#   admin preview: bi_security.viewer_view_as(db, admin, ws_id, member_id)
#   embed request: claims = bi_security.verify(db, token, origin=bi_security.request_origin(request.headers), kind="dashboard")
#                  viewer = bi_security.viewer_from_embed(claims)   # then check claims.object_id yourself
# pandas path (saved queries run on a frame, pivots, dashboard panels on a data source):
df = bi_security.secure_frame(db, viewer, "data_source", data_source_id, df)    # BEFORE any filter / group / count
# SQL path (after validate_readonly_query / limited_select, before executing):
sql, params = bi_security.secure_sql(db, viewer, "data_source", data_source_id, query, columns=output_columns, kinds=kinds)
#   -> "SELECT * FROM (<query>) AS rls_scope WHERE (\"col\" IN (:rls_0, ...))" ; run with bound params only; quote="`" for MySQL.
# Anything that returns raw rows or column facts (downloads, previews, profiles):
bi_security.guard_raw_access(db, viewer, "data_source", data_source_id)
```
Both seam functions return the input unchanged for an unenforced viewer or an unprotected target and raise a coded 403
(`rls_*`) otherwise; never catch and continue. The plan-based paths just need to go through
`api/ask_data._run_plan(ds, user, db, plan, catalog, viewer)` / `_prepare(..., viewer)`. Dashboards / reports / the
semantic layer: pass the REPORT OWNER's viewer only if the report is meant to show everything; a report emailed to
others must use `viewer_view_as`-style viewers per recipient (not built; see gaps). For an embedded dashboard use
`bi_security.embed_headers(claims.origins)` on the page response.

## Caps / env / deps
`PlanLimits.max_rls_policies` (evaluation 10) and `max_embed_tokens` (25) in `PlanLimitsRead`, usage rows `rls_policies`,
`embed_tokens` (UI + billing). Settings `PYCARET_RLS_MAX_ATTR_KEYS/_ATTR_VALUES/_VALUE_CHARS/_SUBJECTS`,
`PYCARET_EMBED_MAX_TTL_SECONDS` (30 d), `PYCARET_EMBED_MAX_ORIGINS`. No new dependencies.

## UI / docs
Settings > Security: `RowSecurityCard` (rules, member attributes, view as) and `EmbedTokensCard` (create, show-once token,
revoke), every field/column with a HelpTip (16 entries en+es, <=320 chars), `api/rowSecurity.ts`. 15 error codes en+es,
docs `security/row-security` and `security/embedding` en+es (+nav).

## Tests (Docker only)
`services/api/tests/test_bi_rls.py` (about 30 tests: counts/schema do not leak, filter bypass attempts, plan-carried rule
rejected, closed cases, OR-additive, SQL-looking values stay data, bound-parameter SQL, executor refuses unsecured frame,
raw routes closed, cross-workspace admin, view-as admin-only, caps, token forgery/expiry/revocation/origin/creator
leaving/kind mismatch, headers, demo block) and `RowSecurityCard.test.tsx`. Existing `WorkspaceSecurity.test.tsx` mock updated.
Run labels: see bottom.

## Gaps / open points
- Raw-read routes not behind `_require_profile_access` (e.g. dataset downloads, SQL preview of a connection) are not guarded.
- Turns stored before a rule was tightened keep their old result in the owner's history.
- The embed page (HTML) itself belongs to the dashboards branch; this branch ships the token, headers and JSON routes.
  The `run_share` kind of the design was dropped: shares are frozen snapshots, not row queries.
- A request without Origin/Referer (server-to-server) is accepted when the token is valid; tokens are bearer secrets.
- Entity targets (semantic layer) are stored but have no consumer yet. Drill / cross-filter specs (design section 2) were not built.
- Emailed reports: per-recipient viewers are not implemented.

## Test runs (Docker, handoff/testrig)
- `an-bi-rls-4`: `test_bi_rls.py` 30 passed (earlier runs -1..-3 fixed test expectations and a real bug: embed responses were not JSON-encoded).
- `an-bi-rls-3`: `test_error_codes.py` has no rls/embed failures; its 3 remaining failures are `scale_dataset_too_large_for_memory` (no en/es string), which came in with the int21 merge and is not from this branch.
- `an-bi-rls-web`: tsc + eslint clean on the new files; `an-bi-rls-web2`: vitest RowSecurityCard + WorkspaceSecurity 16 passed. (HelpTip test passed in the first web run.)
