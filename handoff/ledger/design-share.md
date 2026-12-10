# Design: public read-only share links (task SHARE)

Branch `feat/studio-v2-share`, worktree `.worktrees/sv2-share`.

## What

From a run's results, an editor presses **Share** and gets a secret link. Anyone with it (no login) sees a frozen,
read-only snapshot: pipeline name, task, dataset shape (rows, columns, target if allowed), preparation steps in plain
names, the model ranking (recipe, metrics), the best model's main charts (optionally every model's), and "Made with
mlflow" with a sign-up link.

## Data model (migration `b3e7c1a9d5f2`, on top of head `a7d3c9e1b5f2`)

- `run_shares`: workspace_id, run_id (cascade), created_by, `token_hash` (SHA-256 hex, unique), the three options,
  `expires_at`, `revoked_at`, `revoked_by`, `payload` (JSON, the allowlisted snapshot).
- `run_share_images`: share_id (cascade), position, `png` (LargeBinary). Charts are rendered at share time and stored
  in the DB (no object-store dependency; deleted with the share or the run).
- Workspace switch lives in `workspaces.config["public_sharing_enabled"]` (default on); no column.

## Token

`secrets.token_urlsafe(32)` (43 chars, 256 bits). Only the hash is stored, so the link is shown once. Lookup is by
hash. Malformed tokens never hit the DB.

## API (all coded errors, en+es in `errors.json`)

Authenticated (`/api/v1`):
- `POST /runs/{id}/shares` (editor on the project) body `{show_column_names=true, show_dataset_name=false,
  include_all_models=false, expires_in_days=30|7|90|null}` -> 201 `{id, token, path:"/s/<token>", ...}`.
  403 `public_sharing_disabled`, 409 `share_limit_reached` (cap `share_max_active_per_workspace`, default 50),
  409 `share_run_has_no_results`, 429 per user. Demo accounts: restricted route in `demo.py`.
- `GET /runs/{id}/shares` (viewer): active links, never the token.
- `DELETE /shares/{id}`: workspace admin (any) or the creator while still an editor. Idempotent.
- `GET /workspaces/{id}/shares` (admin), `GET|PUT /workspaces/{id}/share-settings` (read: member, write: admin).

Public (no auth, no cookies):
- `GET /s/{token}` HTML page, `GET /s/{token}/chart/{n}.png`, `GET /api/v1/public/shares/{token}` JSON.
- Unknown / malformed / revoked / expired token and a workspace with sharing off all answer the identical 404
  (`Cache-Control: no-store`). Per-IP limit on every public hit (120/min) and a tighter one on misses (20 per 10 min).
- Headers: `X-Robots-Tag: noindex, nofollow, noarchive`, `Content-Security-Policy: default-src 'none'; img-src 'self'
  data:; style-src 'sha256-...'; ...`, `Referrer-Policy: no-referrer` (the token is in the URL), nosniff, DENY framing,
  `Cache-Control: public, max-age=60`.

## Privacy

`sharing/snapshot.py` builds the payload field by field and `validate_payload` rejects any key outside the allowlist.
Included: pipeline name (spec or experiment name), task, rows, columns, target (only with column names on), dataset
name (only if opted in), step display names (no params, no columns), per model: rank, display name, kind, recipe name,
numeric metrics, best/baseline flags. Never: row values, ids, emails, workspace/project names, data source details,
paths, setup params. With column names off the target and the feature-importance chart are left out. Class labels
appear in a confusion matrix chart (they are the target's values, aggregated); noted for the owner.

## Charts

`sharing/charts.py` reuses `api/plots._compute_run_plot` on the trial's stored model and the run's dataset, renders PNG
through plotly/kaleido (already an engine dependency), under a wall-clock budget (`share_render_budget_seconds`, 90 s)
and size caps; a chart that fails is skipped. Rendering is synchronous inside the create request (rate-limited).

## Page: deviation from the brief

The brief says "served by the web app". The page is **server-rendered HTML by the API at `/s/<token>`**, reached
through the web container's nginx (`location /s/` proxies to the API; Vite dev proxy `^/s/.*`). Reasons: open-graph
previews are read by crawlers that run no JavaScript, the CSP can forbid scripts entirely, and no token or session
logic ships to the browser. It is bilingual (`?lang=` or Accept-Language), light/dark by `prefers-color-scheme`, and
responsive (tables scroll on phones). The in-app UI (dialog, workspace card) is React with en+es catalogues.

## UI

`ShareButton` (results, editors only): options with privacy defaults, expiry, link shown once with Copy, active links
with Turn off, HelpTip. `PublicLinksCard` (Settings > Integrations): admin switch + all active links.

## Limits / open questions

- Cache: a revoked link can keep answering from a shared cache for up to `share_cache_seconds` (60).
- Views are not counted (no writes on public traffic).
- Images are stored in the DB (up to 12 MB per share); move to the object store if shares get numerous.
- No per-workspace override of the cap, no email on share.
