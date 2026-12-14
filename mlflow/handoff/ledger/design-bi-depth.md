# Design: bi-depth (wave 2) — API contract the web app codes against

Branch `feat/w2-bi-depth`. Backend is committed (see `services/api/pycaret_server/dashboards/*`, `api/dashboards_depth.py`,
`semantic/ask.py`, `datasources/gsheets_driver.py`, tests `services/api/tests/test_dashboards_depth.py`, `test_bi_depth_connect.py`).
All paths are under `/api/v1`.

## Dashboard document (spec) additions
Top level: `theme: {palette: default|ocean|forest|sunset|mono|contrast, accent?: "#rrggbb"}`,
`calculations: [{id, label, formula, decimals?, unit?: count|money|percent|other}]` (max 10; formula = `semantic.formula` grammar
over **column slugs** of the panel result: lower case, runs of other characters become `_`, e.g. "Net sales" -> `net_sales`;
functions `abs round coalesce min max safe_div`; no time functions).

Panel `kind` is now one of: `kpi table bar line pie text scatter area stacked_bar stacked_area combo heatmap funnel gauge map retention`.
- grouped kinds (need a plan/metric grouped by one column): `bar line pie area stacked_bar stacked_area combo funnel map`;
  `kpi`/`gauge`: one ungrouped value; `heatmap`: a **plan** with exactly two `group_by` + aggregations; `scatter`: a plan with `select` of two numeric columns (+ an optional label column) or two numeric aggregations; `retention`: a cohort pivot.
- sources (exclusive): `{data_source_id, metric|plan}`, `saved_query_id`, `kpi_source`, **`semantic: {model_id, request}`**
  (request = semantic query request: `{measures, dimensions, filters, order, limit}`), **`pivot_id`** (saved pivot) or
  **`data_source_id + pivot_spec`** (inline pivot spec: pivot / segment_compare / cohort / funnel).
- options (all optional): `format: [{op: gt|gte|lt|lte|eq|ne|between, value: number | [lo,hi], tone: good|warn|bad|info|muted, column?}]` (max 6, first match wins),
  `calc: [calculation ids]` (max 5; appended as numeric columns), `line_series: [col names]` (combo), `gauge: {min, max}` (gauge, default 0..100),
  `map_region: world|us` (map; region cells = ISO2/ISO3 code or name), `on_click: cross_filter|drill`, `drill: {to: dashboard|explore|rows, dashboard_id?}`,
  `stale_after_hours: 1..8760`, `mobile: {order?: 1..99, hide?: bool}` (text panels accept only `mobile`).

## Render (`GET /dashboards/{id}/render?filters=<json>`)
`filters` JSON adds `cross: {"<column>": {"values": ["a"], "from": "<panel id>"}}` (max 4 columns, 20 values): applied to every panel that has that
categorical column, except the panel named in `from`. Response adds top-level `theme`, `calculations`, `filters.cross`.
Per panel (besides the old keys): by kind
- `kpi`/`gauge`: `value`, `label`, gauge also `min`, `max`;
- series kinds (`bar line pie area stacked_bar stacked_area combo`): `x` (label column), `series` (numeric columns), combo also `line_series`;
- `funnel`: `x`, `series`, `steps: [{label, value, pct_first, pct_prev}]`;
- `scatter`: `x`, `series`, `points: [{x, y, label}]`, `truncated_points`;
- `heatmap`/`retention`: `heat: {x_label, y_label, value_label, xs[], ys[], values[][], truncated, percent?}`;
- `map`: `map_region`, `regions: [{id, name, value}]`, `unmatched` (count of labels that matched no region);
- all: `columns`, `kinds`, `rows`, plus `tone` (kpi/gauge), `cell_tones` (table, same shape as rows), `point_tones` (per row of the first series),
  `click: {column, action: cross_filter|drill, drill: {...}|null}` (only when `on_click`/`drill` is set and the group column is categorical),
  `freshness: {as_of, age_hours, limit_hours|null, stale: true|false|null, refresh_failed}` (stale null = no limit set),
  `semantic_model: {id, name, version}`, `pivot_kind`, `matched_rows`, `mobile`.
Public snapshot payload keeps the same keys (no ids), plus `theme`, per panel `stale` (bool) and `as_of`.

## New routes (tag `dashboards`)
- `GET /dashboard-schema` kinds, grouped/single kinds, themes `[{id,label{en,es},colors[8]}]`, tones, format ops, map regions, calc functions/units, clicks, drill targets, export formats, limits.
- `GET /dashboard-maps/{region}` `{viewBox:[0,0,w,h], features:[{id,a3,name,d}]}` (d = SVG path).
- `GET /workspaces/{ws}/dashboard-templates` `{items:[{id,builtin,name{en,es},description{en,es},slots:[{key,kinds[],label{en,es}}],panels}], max_templates}`;
  `POST` `{name, description?, dashboard_id}` (keeps a dashboard as a template; the data source becomes a placeholder); `DELETE .../{tid}`.
- `POST /workspaces/{ws}/dashboards/from-template` `{template_id, data_source_id, mapping:{slot: column}, title?, note?}` -> the new dashboard (detail shape).
- `POST /dashboards/{id}/panels/{panel}/rows` `{filters?, select?: {column: [values]}, limit?}` -> `{columns, kinds, rows, matched_rows, truncated}` (drill-through).
- `POST /dashboards/{id}/export` `{format: png|pdf, filters?, version?, lang?: en|es}` -> file bytes (`Content-Disposition: attachment`).
- `GET|POST /dashboards/{id}/comments` (`POST {body, anchor?}`; `GET ?anchor=`), anchor `panel:<id>` or `panel:<id>@<x label>` (an annotation). Comment objects gain `anchor`; target_type `dashboard`.

## Semantic models
- `GET /workspaces/{ws}/semantic-models/{id}/ask/schema` -> `{entities:[{key,label,columns:[{name,role,label}]}], measures:[{key,label,unit,description,formula}], hierarchies, llm_available, max_question_chars}`.
- `POST /llm/workspaces/{ws}/semantic-models/{id}/ask` `{question}` -> `{question, request|null, result|null, summary, error_code: null|"ask_unanswerable", model}` (request is advisory; result has the same shape as `/query`).
- `GET /data-sources/{id}/ask/schema` gains `semantic_models: [{id, name}]` (models that read the source).
- The existing semantic PUT/validate/query/import-metrics routes are unchanged (`semantic.ts` client).

## Sources and freshness
- Connection kind `google_sheets`: config `{spreadsheet (link or id), sheet?, range?, auth: link|api_key|service_account}`; secret = API key (api_key) or the service account JSON (service_account); none for `link`.
- `PUT /data-sources/{id}/auto-refresh` accepts `freshness_sla_hours` (1..8760 | null); `GET` returns `settings.freshness_sla_hours`. A source older than its limit alerts (inbox verb `data_source.stale`, mail, webhook `data_source.stale`) once per outage; a failed scheduled refresh also goes to the inbox (`data_source.refresh_failed`).

## Usage / limits
`PlanLimits.max_dashboard_templates` (10), `max_dashboard_exports_per_day` (50); usage rows `dashboard_templates`, `dashboard_exports`. Codes: see `errors.json` block "bi-depth" (dashboard_calc_*, dashboard_drill_target_invalid, dashboard_rows_unsupported, dashboard_panel_not_found, dashboard_map_not_found, dashboard_template_*, dashboard_export_*, comment_anchor_invalid).
