# w2 bi-depth web slice C report

Branch feat/w2-bi-depth-web-c. Slice: connectors, freshness UI, usage rows, inbox kinds, docs.

## Built
- Google Sheets (`google_sheets`) in the web app: fields spreadsheet/tab/range/auth select (link, api_key, service_account); secret field hidden for `link`, required for the other two (Connections dialog and Add data Test button enforce it); service account JSON in a textarea with "share the sheet with <email> as Viewer" read from `client_email`; per-mode how-to hints; kind label, field/secret labels (en+es); wired into NEW_CONNECTION_KINDS and NO_SQL_KINDS. Helpers take an optional `values` argument (kindUsesSecret, secretLabel, storeKeyHint, secretKindFor, selectChoices(key, kind)).
- DataRefreshCard: "Freshness limit" input (blank = none, 1..8760, validated), sent as `freshness_sla_hours` only when changed (null removes), status line "Last refreshed <time> (<n> h ago), limit <m> h", amber Stale badge, red "Last refresh failed (<code>)", note on inbox + e-mail + webhook `data_source.stale` / `data_source.refresh_failed`.
- Inbox: `data_source.stale` verb (en/es); `kinds.dashboard` es now "Panel de control"; comment target `dashboard` added to CommentTargetType, COMMENT_BASE and the workspace-level check in CommentsPanel. Links come from the server entity registry (already maps dashboard to /workspaces/{ws}/dashboards/{id}).
- Usage: rows `dashboard_templates`, `dashboard_exports` (labels, icons, help), PlanLimits fields.
- Help area `bidata` (en/es, registered in resources.ts and HelpId).
- Docs (en+es): new `modeling/dashboards-in-depth`, `guides/data/connect-google-sheets`; freshness section in connections; "Ask in words" + SDK/MCP in semantic-models; 4 MCP tool rows; nav entries; es sourceHash stamped.

## Not done / decisions
- Stale badge in Datasets/AllDatasets lists: skipped. The data-source list serialiser (`api/data_sources.py::_serialise`) has no last_refresh fields (only config.freshness_sla_hours), and the brief forbids backend changes.
- No "chart view" note for Explore/semantic models (UI owned by another slice, not verified).
- Docs statements about UI behaviour of other slices (cross-filter, drill) are limited to what the backend contract guarantees.
- Backend untouched.

## Tests
Files: connectionForm.helpers.test.ts, ConnectionForm.sheets.test.tsx (new), DataRefreshCard.test.tsx, inbox.helpers.test.ts, UsagePlan.test.tsx. Run label w2bd-c-1 (see below for result).
