# design-bi-rls: viewer-level row security, drill / cross-filter specs, embedding (wave BI, 2026-12-13)

Branch `feat/studio-v2-bi-rls` (worktree `.worktrees/sv2-bi-rls`), on top of `feat/studio-v2-enterprise`.
Clean-room: the market pattern (bi-competitors.md section 2.1 item 5, 2.3 item 4, 2.8 item 2, 2.4 item 4) is
followed in behaviour only: "role = filter per table, evaluated for the viewer, additive across roles, viewer-level
only, no role = nothing, view-as to test, embed identity carried in a signed token". No code, text or UI is copied.

## 1. Row-level security

### Model
- `rls_policies`: workspace, `name`, `target_kind` (`data_source` | `entity`), `target_id`, `column`, `op`
  (`eq` | `in`), `value_source` = `{"attr": key}` | `{"role": true}` | `{"user": true}` | `{"literal": [..]}`,
  `subjects` = list of `{"type": role|user|group|share|embed, "id": str}`, `enabled`, audit columns.
  `entity` is accepted so the semantic layer (unmerged) can bind policies by entity slug; only `data_source` has a consumer today.
- `member_attributes`: (workspace, user, key) unique, `values` = JSON list of strings. Key `[a-z][a-z0-9_]{0,39}`,
  at most 8 values... (see caps below). The reserved key `group` makes the member match `group` subjects.
- `embed_tokens`: the revocation and audit row of a signed token (jti), see section 3.

### Semantics
- A target is *protected* when it has at least one enabled policy.
- *Enforced principals*: workspace roles `viewer`, `service_account`, `annotator`; every share / embed viewer;
  and an admin using "view as". Owners, admins and all editor-class roles bypass (they can read the data anyway).
- For an enforced principal on a protected target: the policies whose `subjects` match the principal are collected.
  Matching is OR-additive across policies (a row is visible if any matching policy allows it); inside a policy the
  single `column op values` clause decides. No matching policy -> `403 rls_no_policy`. Matching policies whose
  attribute is not set for the viewer contribute no rows; if none can contribute -> `403 rls_attribute_missing`.
  A policy column that does not exist in the data -> `403 rls_column_missing` (closed, never "show all").
- Values are never interpolated: comparison is `Series.isin(list)` after coercing the values to the column kind
  (text exact, numeric parsed, boolean parsed; anything that does not parse is dropped). Nulls never match.
  Attribute values are length / count capped, control characters stripped.

### Enforcement point (not the UI)
`pycaret_server/bi_security.py` is the seam. `resolve_scope(db, viewer, target)` -> `RowSecurity | None`;
`apply_policies(plan, viewer, target)` returns a copy of a validated plan carrying the reserved key `row_security`
(`{"any_of": [[{column, op, values}, ...], ...]}`), a key that `dsl.validate_plan` rejects from user input
(unknown key), so a caller can never supply or strip it. `executor.execute` evaluates `row_security` on the frame
FIRST, then everything else (filters, group by, metrics, sort, limit, counts) only ever sees the allowed rows.
`Prepared.protected` makes the executor refuse a plan on a protected dataset that lacks `row_security` (fail closed
even if a caller forgets to call the seam). `executor.restrict(prepared, row_security)` gives the same masked frame
to the schema / facts / LLM prompt path, so min/max/samples/distinct/row counts do not leak. The plan stored and
returned to the user never contains `row_security` (policy internals stay private).
Wired now: ask_data (`/ask/run`, `/ask/schema`, LLM ask), the embed routes, and a guard on the raw profile route.
Dashboards / pivots / semantic entities call `apply_policies` the same way.

### View as
Admin-only query parameter `view_as=<user_id>` on `/ask/schema|run|drill`, and `POST /workspaces/{id}/rls/preview`
(which policies match, how many rows are visible, or the coded refusal). Never allowed for non-admins.

### Caps
`PlanLimits.max_rls_policies`, `max_embed_tokens` (evaluation: 10 and 25); settings `rls_max_attr_keys` (20),
`rls_max_attr_values` (50 per key), `rls_max_value_chars` (120), `rls_max_subjects` (20).

## 2. Drill and cross-filter as portable specs (`ask_data/drill.py`, pure functions)

- `drill`: `{"hierarchy": [{"column","part"?|"bins"?}, ...], "level": i, "selected": value | {"range":[lo,hi]}}` applied to a
  plan whose `group_by[0]` is `hierarchy[i]`: adds the filter "level i = selected" (date parts use `part` + `eq`,
  bins use `between`), replaces that group key with `hierarchy[i+1]`, keeps aggregations, limits and other filters.
  Last level -> `drill_no_next_level`. Output is a normal plan, validated by `validate_plan` in the API.
- `cross_filter`: `{"source_panel": id, "selection": [{column, part?, op: eq|in|between, value}], "panels": [{id, plan, dimensions?}]}`.
  Each other panel that shares a dimension (its `dimensions`, default = its group-by and filter columns) gets the
  selection added as AND filters (deduplicated, within the 8-filter cap); panels that do not share it are returned
  unchanged and listed in `skipped`. Output plans are validated.
- API: `POST /data-sources/{id}/ask/drill` and `/ask/cross-filter` compute the plans (optionally run the drill).
  Because RLS lives in the executor, a drill or cross-filter can only narrow what the viewer may see.

## 3. Embedding

- Token: `v1.<base64url(json claims)>.<base64url(HMAC-SHA256)>`, key derived from `jwt_secret` with a fixed label
  (`embed-v1`), constant-time compare. Claims: `jti, ws, kind (run_share | data_source), obj, aud (list of origins),
  attrs, scope="read", iat, exp`. Max lifetime `embed_max_ttl_seconds` (30 days), default 1 hour.
- Verify (`verify_embed_token(token, origin=...)`): format, signature, expiry, then origin in `aud` when the request
  states one (Origin, else the Referer's origin); revocation and the target's liveness are checked by the route with
  the DB row. Errors: `embed_token_invalid`, `embed_token_expired`, `embed_origin_not_allowed`.
- Routes: `POST /workspaces/{ws}/embed-tokens` (editor+; returns the token once), `GET` list, `DELETE /embed-tokens/{id}`;
  public `GET /embed/{token}` (share page for a `run_share`), `GET /embed/{token}/chart/{n}.png`,
  `GET /api/v1/embed/{token}/ask/schema` and `POST .../ask/run` (read-only, RLS from the token's `attrs`).
- Headers: `Content-Security-Policy: ... frame-ancestors <allowed origins>` (no `X-Frame-Options`), `Referrer-Policy: no-referrer`,
  `Cache-Control: no-store`, no `Set-Cookie`, no CORS. Cookies and Authorization headers are ignored on these routes.
- An embed viewer is an enforced principal with role `embed`, share id (run share) and jti; attributes come ONLY from the
  signed claims (minted by an editor / the customer's backend through an API key), never from the browser.

## 4. Web
Security section gets a "Row security" card (policies list / create / enable / delete, member attributes editor,
"view as" preview) and the share dialog gets "Embed" (origins, lifetime, attributes, iframe snippet, active tokens with revoke).
en + es i18n, HelpTips (<= 320 chars), vitest.

## 5. Open points (for the owner, see the task report)
Admin-minted attributes are trusted by construction; other raw-read routes (dataset downloads, SQL preview) are not yet
guarded for enforced viewers; turns stored before a policy was tightened keep their old result.
