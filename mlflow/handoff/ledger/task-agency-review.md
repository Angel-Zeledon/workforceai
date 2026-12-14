# Security review: feat/studio-v2-agency (main...HEAD, services + apps/web/src)

Scope read: agency/{core,html,logos,pdfbrand,portal,usage}.py, api/agency.py, api/client_portal.py,
diffs of projects.py, shares.py, public_forms.py, sharing/page.py, pubform/page.py, pdfdoc.py, text.py,
scopes.py, config.py, db/models.py, web Clients.tsx (grep for sinks). Tests not run (read-only review).

## What holds up

- Client link token: `secrets.token_urlsafe(32)` (256 bits), only the SHA-256 is stored, shown once,
  `TOKEN_RE` 32-128 chars before any DB lookup. Unique index on `token_hash`.
- Expiry: `expires_at` NOT NULL, default 30 d, hard cap `agency_link_max_days` (365), `link_is_live`
  rejects null/past. Revocation is a DB flag read on every request (no caching of pages: `no-store`;
  logo cache is `private` and keyed by the secret URL).
- Also dead when: sharing disabled for workspace, creator left workspace/inactive, client deleted or
  moved workspace, plan lacks agency, no public base URL. All answer the same 404 (`share_not_found`),
  and misses are counted per IP (`_miss`), views rate-limited (`_view_guard`).
- Scope: every public query starts from `Project.client_id == client.id AND workspace_id == client.workspace_id`
  (`run_of_client`, `client_projects`); trial must satisfy `trial.run_id == run_id` and run in client scope
  (PDF route). Deployments filtered by `deployment_projects` (workspace-scoped) intersected with client's
  project ids. Another client's run, unassigned project, other workspace => 404.
- Cross-workspace on clients: `get_client` checks `workspace_id`; `projects.py` attaches only via
  `core.get_client(db, workspace_id, ...)`; list/get need workspace membership; mutations need admin.
  `brand_for_project` re-checks client/project workspace equality.
- White label XSS/CSS: colour is `#rrggbb` regex-validated on write (`clean_color`, strips first) and again in
  `css_extra` (falls back to default); CSP carries the sha256 of exactly the served stylesheet, no inline style
  attributes, no script. All names/labels/agency name go through `escape(..., quote=True)`. Logo is not a URL:
  it is uploaded, size/pixel capped, decoded and re-encoded to PNG (SVG refused), served from same-origin
  `/c/{token}/logo?v=<etag>` with `nosniff`. `v` only affects cache headers. No user-controlled URL anywhere.
- PDF: logo re-decoded from stored PNG with `formats=["PNG"]`, thumbnailed; failures degrade to no logo.
- Team gating: `require_agency` on create/update client, set agency profile/logo, create link, attach project;
  public side re-checks the plan at view time (`brand_for_client` returns None => 404), so a downgrade kills links.
  Self-host (`limits is None`) = allowed, matches stated intent.
- Link/logo creation is SESSION_ONLY (API keys cannot mint links); manage + usage routes rate limited.
- Usage CSV: `_cell` prefixes `' ` for `= + - @ \t \r`; only client/project names are free text, numbers are ints/floats.
  Admin-only, rate limited, `no-store`.
- `/c/` and `/api/v1/public/clients/` added to the log redactor.

## Findings (non-blocking unless listed under MUST)

SHOULD
1. Project attach authority is wider than link authority. `projects.py` `create_project` (any workspace writer)
   and `update_project` (project owner) can set `client_id`; only admins can mint links. Attaching a project
   immediately exposes all its succeeded runs (incl. projects with restricted membership) to every live link
   of that client. Consider requiring workspace admin for attaching, or at least documenting it. Detaching is fine.
   (api/projects.py `_client_for_project`, called from create/update)
2. `usage.parse_month` uses `re.match` with `$`, which accepts `"2026-12\n"`; the label then goes into
   `Content-Disposition` (api/agency.py `clients_usage_csv`) and would 500 at the server layer. Use `fullmatch`.
   Same `$` quirk exists in `COLOR_RE`/`_COLOR` but the value is stripped before storage, so not reachable.
3. Client-portal PDF (`/c/{token}/runs/{id}/trials/{id}/report.pdf`) uses `report_facts.gather`, which includes
   column names (top features, weakest segment column, data-warning columns), whereas the portal JSON/HTML call
   `build_payload(show_column_names=False, show_dataset_name=False)`. Pick one policy; if hiding is intended
   for clients, the PDF leaks what the page hides. (api/client_portal.py `public_client_report`)
4. Branding is resolved at view time for existing share links and public forms, so a client's name (and agency
   name) now appears on shares created before agency mode (og:site_name, header). Intended white-label, but it is
   a disclosure of client identity to holders of old links; worth a line in the UI/help.
5. `_creator_still_in` only checks membership, not role: an admin who minted a client link and was demoted to
   viewer keeps it alive. Same as run shares; consider requiring admin for client links.
6. `list_clients` returns `contact_name`/`contact_email` to every workspace member (incl. viewers) for all
   clients, regardless of project access. Consider hiding contacts from non-admins.
7. `run_of_client` does not require `Run.status == "succeeded"`/`Run.source is None` like `overview` does, so a
   client can open any run id of their project (ranking requires trials, so impact is small).
8. `/clients/usage[.csv]` is not plan-gated (admin only, returns only the caller's workspace); harmless.

MUST
(none)

VERDICT: SHIP
