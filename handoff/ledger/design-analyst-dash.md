# Design: dashboard builder (WAVE ANALYST, 2026-12-13)

Branch feat/studio-v2-analyst-dash (worktree sv2-analyst-dash, from feat/studio-v2-enterprise). Goal: a data analyst
builds and shares dashboards from governed metrics and saved Ask-your-data queries, no separate BI subscription.

## What exists (reused, not rebuilt)
- `metrics/` governed definitions; `metrics.service.load_catalog` = approved metrics by slug; the Ask DSL aggregation
  `{"fn":"metric","metric":slug}` is validated and run by `ask_data.executor` (pandas, no eval/SQL, row/memory/time caps).
- `api/ask_data.py`: `_data_source` (authz), `_prepare` (stored upload or snapshot, capped), `_slot` (concurrency), `_limits`,
  `_schema` (cached column facts), `_plan_api_error`.
- `api/shares.py` + `sharing/`: token (32 bytes, SHA-256 stored), workspace switch `public_sharing_enabled`, per-IP view and miss
  limits, public headers (CSP, noindex), server-rendered no-script HTML page. Run shares are specific to runs (RunShare), so
  dashboards get their own table but reuse the helpers.

## What we add
Package `pycaret_server/dashboards/` (spec, filters, render, service, page) + router `api/dashboards.py` (tag `dashboards`).

### Document (one JSON per version)
```
{ "title", "description"?,
  "filters": [ {"id","type":"date_range","label","column"?,"default"?:{"last_days":N}|{"from","to"}},
               {"id","type":"categorical","label","column","default"?:[..]} ]      # <= 6
  "panels":  [ {"id","kind":"kpi|table|bar|line|pie|text","title","width":1..12 (default 6),"height":1..4 (default 2),
                data panels: "data_source_id" + ( "metric": slug [+ "group_by":{"column","part"?}, "sort":"value_desc|value_asc|label_asc",
                "limit"] | "plan": <Ask plan> ), "date_column"?, text: "text" <= 2000 chars (plain text, never HTML) } ]  # <= 24
```
Panel order in the list = layout order (a 12-column wrapping grid; width/height are hints). kpi: one value (no group_by);
table: rows; bar/line/pie: first output column = label/x, others = numeric series (pie: first series, <= 12 slices).
Metric panels become a plan (`fn: metric`, optional group_by, sort, limit); plan panels are validated against the source's
real columns at save time (`ask_data.dsl.validate_plan`) and again at render.

### Global filters
Definitions live in the document; values come in the render request (`filters` = JSON `{"date":{"from","to"}|{"last_days"},
"values":{"<filter id>":[..]}}`), falling back to filter defaults. Applied per panel as extra Ask filters: date_range on
`filter.column` or the panel's `date_column` or the metric's time column (`gte from`, `lt to+1day`); categorical = `in`.
A panel whose source lacks the column (or the column is the wrong kind) skips that filter and reports it in `skipped_filters`.
Own filters + global filters must stay <= 8 (else a coded panel error).

### Versioning
`dashboards` (workspace, name, created_by, current_version, archived_at) + `dashboard_versions` (dashboard CASCADE, version, spec,
note, created_by). Every spec edit = new version (optimistic: body `base_version`, 409 `dashboard_version_conflict`); the last
30 versions are kept (`dashboard_versions_keep`). Restore = copy an old version as a new one.

### Share link
`dashboard_shares` (dashboard CASCADE, workspace, created_by, token_hash unique, version, filters, expires_at, revoked_at,
payload JSON). The payload is a FROZEN render (titles, text, panel tables, units; no ids, no source or metric slugs, no emails),
computed when the link is made (editor, rate limited), so the public page never opens a dataset. Public: JSON
`/api/v1/public/dashboards/{token}` and HTML `/s/d/{token}` (no script, `<meter>` bars, bilingual). Same 404 for unknown / revoked /
expired / sharing off / creator gone. Cap `dashboard_share_max_active` per workspace.

### Safety and limits
No eval, no SQL, no HTML from users (the page escapes; text panels are plain). Server caps: 24 panels, 6 global filters,
`dashboard_render_seconds` (20) whole-render deadline (remaining panels get coded error `dashboard_panel_deadline`),
panel rows <= `dashboard_panel_max_rows` (100), the Ask read-row/memory/time caps per panel, one concurrency slot per render,
rate limit `dashboard_render` per user. Per-panel failures never fail the render: the panel carries `{error:{code,params}}`.
PlanLimits `max_dashboards` (evaluation 10; unlimited on a licensed install) shown on the Usage page; code `dashboard_limit_reached`.

### API (/api/v1)
GET/POST /workspaces/{id}/dashboards; GET/PATCH/DELETE /dashboards/{id}; GET /dashboards/{id}/versions; POST /dashboards/{id}/restore;
GET /dashboards/{id}/render?filters=&version=; GET/POST /dashboards/{id}/shares; DELETE /dashboard-shares/{id};
public GET /api/v1/public/dashboards/{token}, GET /s/d/{token}. Members read and render; writers (not viewer) create/edit/delete;
a viewer needs access to a panel's data source or that panel shows `dashboard_source_forbidden`.
Audit events dashboards.create/edit/delete/restore/share/unshare (ids only, no values). Demo accounts: no writes, no shares.

### Web
Dashboards page (workspace nav): list (create, duplicate-free open, delete), editor (title, panel list with add/edit/remove/move
up-down, panel form: kind, source, metric or plan JSON, group by, sort, limit; filter definitions), render view (filter bar, grid
of panels; small SVG bar/line/pie; kpi; table), versions drawer, share dialog. en+es, HelpTips <= 320 chars.

### Not built (seams)
Scheduled email of a dashboard, drill-through, cross-source joins, pin-from-Ask button (the plan JSON is accepted as is), MCP tools,
per-panel cache, drag-and-drop layout (order + width instead).
