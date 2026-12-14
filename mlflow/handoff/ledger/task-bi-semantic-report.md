# task-bi-semantic report

Branch `feat/studio-v2-bi-semantic` (worktree `.worktrees/sv2-bi-semantic`), merged `feat/studio-v2-int21` first (one conflict in `serving.py`: kept the integrity check plus int21's `_loads`).

## Built
- `services/api/pycaret_server/semantic/`: `spec.py` (strict normalisation, relationship graph checks), `formula.py` (own parser, 400 chars / 60 nodes / depth 10), `timewin.py` (period ordinals and windows), `query.py` (pure engine), `service.py` (versions, caps, loaders, import of governed metrics).
- Governed metrics: a measure of kind `metric` evaluates the APPROVED version through the existing catalogue (`metrics.service.load_catalog`), is decomposed into leaves so time helpers work on it, and the answer lists the metrics and versions used. `import-metrics` adds one measure per approved metric (idempotent). A later-withdrawn metric gives `semantic_metric_unavailable`.
- All data access goes through Ask-your-data's loader (`_data_source`, `_prepare`, slot semaphore, row and memory caps) and its filter grammar; nothing is evaluated as code; no SQL.
- Routes (tag `semantic-models`): see release notes; read = workspace member, write = `require_workspace_writer`, workspace-scoped (other workspace: 404; foreign data source: `data_source_not_found`).
- Migration: `d5b7c9e1a3f0`, down_revision `a8c2e4f6b1d3` unchanged.
- Caps: `max_semantic_models` (evaluation 5), `max_semantic_join_rows` (evaluation 5,000,000) in `PlanLimits`, `PlanLimitsRead`, web types, usage meter `semantic_models`. Env: `PYCARET_SEMANTIC_TIME_LIMIT_SECONDS` (20), `PYCARET_SEMANTIC_MAX_JOIN_ROWS` (20,000,000).
- Web: `pages/SemanticModels.tsx` (list, editor for tables / relationships / measures / hierarchies, validate, save, import governed metrics, preview), `api/semantic.ts`, settings section `semantic`, command palette keywords, en+es strings, 16 HelpTips (+1 usage tip), all in `help/data.json`.
- Docs: `apps/site/content/docs/{en,es}/guides/data/semantic-models.mdx`, in the nav.
- Errors: 21 `semantic_*` codes en+es.
- New deps: none.

## Tests (Docker, `handoff/testrig`)
- `an-semantic-2`: `test_semantic_engine.py` (13) + `test_semantic_api.py` (6) + `test_error_codes.py`: 24 passed, 3 failed. The 3 failures are `scale_dataset_too_large_for_memory`, an int21 code with no en/es string (not from this branch; present on `feat/studio-v2-int21`).
- `an-semantic-web-2`: tsc, eslint and vitest (SemanticModels, UsagePlan, HelpTip, nav, i18n): 222 passed, EXIT 0.
- Earlier runs `an-semantic-1`, `an-semantic-web-1` found two real bugs, fixed: a class name that the error-code scan mistook for dataprep's, and `_many` key suffixes in es.

## Gaps
- Ask-your-data bridge (model as a virtual source, `ask_bridge.plan_to_request`) from the design note NOT built; `query` takes the model's own request shape. Dashboards can call `semantic.query.resolve_query` directly.
- Editor does not edit per-column roles / hidden / labels or measure filters (the API does); entity columns default from the data.
- Preview is a table only (no chart); no `use_relationships` or filters in the preview UI (API supports both).
- No MCP/SDK read tools. No row-level security (separate wave).
- Whole-query results are not cached; entity frames are reloaded per query.
