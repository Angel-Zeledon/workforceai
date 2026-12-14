# Design: Agency / consultant mode (market research row 11)

Branch `feat/studio-v2-agency`, worktree `sv2-agency`. For freelancers and consultancies that serve several clients from one workspace.

## Decisions

1. **A "client" is a light entity inside a workspace, not a new tenancy level.** Projects get a nullable `client_id`. Authorization, roles, quotas and billing stay on workspace and project exactly as today. A project without a client behaves as before.
2. **Client view = a read-only link, not a guest account.** The existing roles (`viewer` workspace role plus project roles) cannot say "only this client's projects" without a new role and changes in every `require_*` helper, which is a large authorization surface. A link scoped to one client reuses the share-link machinery (hashed 32-byte token, expiry, revocation, creator-still-in-workspace rule, per-IP rate limits, strict CSP, no cookies) and cannot reach anything but that client's projects by construction: every public query starts from `clients.id` and joins down.
3. **Branding is resolved at view time**, from the run or deployment's project -> client. Changing the logo or colour updates existing share links, forms and PDFs. Nothing is copied into snapshots.
4. **Plan gating:** a new plan limit `agency` (bool). `free` and `pro`: false; `team`: true; self-hosted: always on. Writes are refused with 402 `agency_requires_team`. Reading existing data and a client's existing links keep working after a downgrade except that branding is no longer applied and links stop answering (they answer the usual 404).
5. **No payment processing.** The usage summary only measures; the agency bills outside the product.

## Data model (one alembic revision, reversible, Postgres + SQLite)

- `clients`: id, timestamps, `workspace_id` (cascade), `name` (80, unique per workspace), `contact_name` (120), `contact_email` (254), `brand_color` (`#rrggbb`, validated), `logo` (blob, deferred, PNG re-encoded), `logo_type`, `logo_etag`.
- `projects.client_id` nullable FK `clients.id` ON DELETE SET NULL (the delete handler also nulls it explicitly because SQLite does not enforce FKs), indexed.
- `agency_profiles`: one row per workspace: `name` (80, "prepared by"), `logo` blob, `logo_type`, `logo_etag`, `show_prepared_by` bool.
- `client_links`: id, timestamps, `workspace_id`, `client_id` (cascade), `label` (80), `token_hash` unique, `created_by` (SET NULL), `expires_at` (always set, default 30 days, max 365), `revoked_at`, `last_viewed_at`, `view_count`.

## API (all under `/api/v1`, tag `agency`)

Authenticated:

| Route | Who | Notes |
|---|---|---|
| `GET /workspaces/{ws}/clients` | workspace member | list with `project_count` (only projects the caller can read), `has_logo`, `logo_version`; `?q=` |
| `POST /workspaces/{ws}/clients` | workspace admin, Team | 409 `client_name_exists`; cap `agency_max_clients` (200) |
| `GET/PATCH/DELETE /workspaces/{ws}/clients/{id}` | read: member; write: admin | delete unassigns projects |
| `PUT/DELETE /workspaces/{ws}/clients/{id}/logo` | admin | raw image body, same sniffing/size/pixel caps/Pillow re-encode as the form logo (same error codes) |
| `GET /workspaces/{ws}/clients/{id}/logo` | member | image bytes, ETag |
| `GET/PUT /workspaces/{ws}/agency` | read: member; write: admin | agency name, `show_prepared_by` |
| `PUT/DELETE /workspaces/{ws}/agency/logo`, `GET .../agency/logo` | admin / member | same logo pipeline |
| `PATCH /workspaces/{ws}/projects/{id}` with `client_id` | project owner, Team | `null` unassigns; the client must be of the same workspace (404 otherwise) |
| `GET /workspaces/{ws}/projects?client_id=` | member | filter; `none` = projects with no client |
| `POST/GET /workspaces/{ws}/clients/{id}/links`, `DELETE /workspaces/{ws}/clients/{id}/links/{link}` | admin | token shown once; browser session only; rate limited; cap 20 active per client |
| `GET /workspaces/{ws}/clients/usage?month=YYYY-MM` and `.csv` | workspace admin | per client and per project: runs, trials, compute seconds, predictions (rows), storage bytes |

Public (no auth, no cookies, no CORS; same 404 for unknown/revoked/expired/plan off/creator left):

- `GET /c/{token}` HTML page, `GET /api/v1/public/clients/{token}` JSON: client name/logo/colour, its projects (name, description), per project the best finished run (rank table of the best model) and the deployments' prediction counts (30 days).
- `GET /c/{token}/runs/{run_id}` and JSON twin: the same ranking view a share shows (no charts), only for runs of the client's projects.
- `GET /c/{token}/runs/{run_id}/trials/{trial_id}/report.pdf`: the model report PDF branded for the client.
- `GET /c/{token}/logo`, `GET /c/{token}/agency-logo`: images (same origin, so the strict CSP stays `img-src 'self'`).

White label on existing surfaces (resolved at view time, Team plan only):

- Share page `/s/{token}`, public form `/f/{token}`: client logo (a form's own logo wins), accent colour, and "Prepared by <agency>" with agency logo when `show_prepared_by`. The page CSS stays a constant plus a validated one-line `:root{--acc:...}` override; the CSP hash is computed for the exact CSS served.
- Model report PDF (`/runs/{run}/trials/{trial}/report.pdf`): client name as brand text, accent colour, client logo drawn as an image XObject (raw RGB + soft mask from the re-encoded PNG, at most 200 px), "Prepared by" in the footer.

## Authorization of the client view

Every public query joins from the link: `ClientLink -> Client -> Project(client_id) -> Experiment -> Run -> Trial / Deployment`. A run, trial or deployment outside that set answers the same 404 as an unknown token. Tests cover: another client's run, an unassigned project's run, a project moved to another client after the link was made (access disappears at once), another workspace, revoked, expired, deleted client, plan downgrade, creator removed.

## Usage summary

Per project in the client (and a total per client), for a month (default current UTC month):
- `runs`: runs created in the month; `trials`; `compute_seconds`: sum of trial `duration_ms` of trials started in the month.
- `predictions`: sum of `prediction_logs.n_rows` of deployments whose run belongs to the project (fallback: pipeline project link) in the month.
- `storage_bytes`: sum of trial `size_bytes` in the project now (a snapshot, not monthly).
CSV: UTF-8 with BOM-less header, formula-injection safe cells (leading `= + - @` prefixed with `'`), one row per project plus a `client total` row, unassigned projects under an empty client. Rate limited; read-only.

## UI

- Workspace settings hub: new section `clients` ("Clients"): list (logo, colour dot, projects, contact), add/edit dialog (name, contact, colour picker with hex input, logo upload), per-client "View links" and "Usage" tabs, agency profile card ("Prepared by"), download CSV. Gated behind the Team plan with an upgrade hint (existing plan-limit pattern).
- Project list (`WorkspaceDetail`): client filter select (All / each client / No client) shown only when the workspace has clients, a client chip on each card, client field in the new-project dialog and the project edit.
- All strings en+es, `HelpTip` on "client", "view link", "prepared by", "compute time"; compact tables; works at 375 px.

## Limits and errors

`agency_requires_team` (402), `client_not_found` (404), `client_name_exists` (409), `client_limit_reached` (409), `client_link_limit_reached` (409), `client_link_not_found` (404), `client_color_invalid` (422), `usage_month_invalid` (422); logo errors reuse `form_logo_type`, `form_logo_too_large`, `form_logo_dimensions`. Rate limits: management writes, link creation, public views and misses (reuse the share settings), usage export.

## Open questions

- A real guest login ("client viewer" role) may be wanted later for clients who want a dashboard they return to; the link is deliberately the smaller, safer first step.
- Per-client branding of the emails sent by prediction schedules is out of scope.
