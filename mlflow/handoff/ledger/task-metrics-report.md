# WAVE9-METRICS report

Worktree: pycaret/.worktrees/sv2-metrics, branch feat/studio-v2-metrics. Commits: bfb0f3be (backend), 96ef5386 (UI, drivers picker, docs). Design: design-metrics.md.

## Built
- Governed metric definitions (draft -> approved -> superseded, versioned), safe expression grammar (no SQL), seeds for orders/customers sources, audit entries, 15 coded errors en+es, migration a7c3e1d5b9f2 after f1a3c5e7b9d2.
- Ask-data: `metric` aggregation in the DSL/executor, approved definitions as read-only LLM context, "Using definition: X (vN, approved by Y)" note, ad-hoc fallback warning, version stored in data_chat_turns.metric_info.
- Drivers: approved-metric picker (`metric_definition`), definition line in the result.
- API router (tag metrics), MCP read tools list_metric_definitions / get_metric_definition, demo restrictions, settings page Metrics, command palette entry, help tips, docs en+es, release notes.

## Verification (nothing run locally)
- Submitted, results pending: metrics-py1 (test_metrics, test_error_codes, test_public_api, test_ask_data_api, test_drivers, MCP test_tools; also listed non-existent test_ask_data.py, expect one "no tests"/not found line; test_ask_data_engine.py not included), metrics-ci1 ALL (tsc, vitest, lint, i18n).
- Test totals: unknown until the controller reads the logs.

## Not done / not verified
- Nothing executed; frontend never compiled. Likely first-failure spots: Select/Dialog/ConfirmDialog/SectionHeader/EmptyState prop names in MetricDefinitions.tsx, dataSourcesApi.list/askDataApi.schema signatures, HelpTip id typing for new help keys.
- Seed detection quality on real stores untested.

## Owner decisions
- A word maps to one approved metric per source (enforced at approval).
- count_distinct metrics are not available in Drivers.
- Approval restricted to owners/admins; no plan gating.
