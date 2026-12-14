# task-analyst-pivot report (2026-12-13)

Branch `feat/studio-v2-analyst-pivot` (worktree `.worktrees/sv2-analyst-pivot`), int21 merged twice (a1a85d53b era and 113f1df37). Design: `handoff/ledger/design-analyst-pivot.md`.

## Built
- Backend `services/api/pycaret_server/pivot/` (spec, engine, models, service) and `api/pivot.py`: pivot (date bucket/part, bins, top-N + Other computed before aggregating, row/column totals, subtotals, percent of row/column/total, ratio and governed-metric measures), segment compare, cohorts, funnels. Strict spec, coded errors `pivot_*` en+es.
- Routes (tag `pivot`, registered): `GET /workspaces/{ws}/datasets/{id}/pivot/schema`, `POST .../pivot`, `GET|POST /workspaces/{ws}/pivots`, `GET|PATCH|DELETE /workspaces/{ws}/pivots/{id}`, `POST .../pivots/{id}/run`. Run = read scope; save/edit = writer, owner or admin to change. Demo accounts can run, not save.
- Migration `c4e6a8b0d2f5` (saved_pivots), down_revision `a8c2e4f6b1d3` (needs the integrator's merge migration).
- Caps (PlanLimits + PlanLimitsRead, evaluation defaults): `max_pivot_cells` 20 000, `max_saved_pivots` 50, `max_pivot_rows` 200 000 (first rows read, `meta.truncated_input`). Env: `PYCARET_PIVOT_MAX_CELLS_CEILING` (200 000).
- Web: `/workspaces/:wsId/explore` (nav: Data > Explore), `pages/Explore.tsx`, `components/explore/*`, `api/pivot.ts`; drag-free field pickers, grid with spans, CSV, saved explorations. en+es `explore` namespace; 19 help entries (`help/data.json` `explore*`, <=320 chars) on every concept, HelpLabel for fields.
- Docs en+es `guides/data/pivot-tables` + nav.
- Deps: none.

## Tests (Docker)
- an-pivot-1: 20 pass, 1 fail (wrong expectation, fixed).
- an-pivot-2: pivot engine + api + demo + error codes: 169 pass, 7 fail (3 test fixes, spec helper `_bad` collided with the error-code scanner wrapper names, renamed `_refuse`).
- an-pivot-4: pivot_engine + pivot_api + error_codes: 135 pass, 3 fail, 1 skip. The 3 are NOT pivot: `scale_dataset_too_large_for_memory` is in `tests/_error_codes.py` EXTRA but has no en/es string in errors.json on int21 (needs a string on int21).
- an-pivot-web-2: tsc clean; vitest 347/348 (selector fixed). an-pivot-web-3: 10 files / 91 tests pass (Explore page, explore components, i18n). eslint flagged an unused import afterwards; fixed (see final run label in the log list below).

## Gaps
- No chart rendering in the Explore grid (the result carries chart-ready series). No dashboards/joins/LLM. Saved pivot edit (rename/spec) has API only, no UI. Explore tests log ECONNREFUSED noise from breadcrumbs (harmless).
