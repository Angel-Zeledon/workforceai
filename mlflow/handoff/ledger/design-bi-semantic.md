# Design: semantic model (WAVE BI, 2026-12-13)

Branch feat/studio-v2-bi-semantic (worktree sv2-bi-semantic, from feat/studio-v2-enterprise). Gap #1 and #2 of bi-competitors.md section 3.4: the metrics layer forbids joins across sources and has no time comparisons; dataprep joins by hand but yields a one-off dataset, not a reusable model.

## Pattern (market behaviour, own implementation)
A star schema: fact tables hold numbers, dimension tables describe them, relationships say how to link them (one side / many side). Measures are named calculations defined once; each visual asks "this measure by that dimension" and the engine finds the joins. Filters travel from the one side to the many side. Only one relationship between two tables is active, others are chosen explicitly. We build exactly this and nothing of a general filter-context language (no CALCULATE-like construct).

## Spec (stored in `semantic_model_versions.spec`, strict, unknown keys refused)
```
{"entities":[{"key","label","data_source_id","columns":[{"name","role":dimension|measure|date|key,"label"?,"hidden"?}]}],
 "relationships":[{"id","from_entity","from_column","to_entity","to_column","cardinality":many_to_one|one_to_many|one_to_one,"active":bool,"label"?}],
 "measures":[{"key","label","description"?,"unit","currency"?,"decimals"?,
              "kind":"aggregate"|"formula"|"metric", ...}],
 "hierarchies":[{"key","label","entity","kind":"date","column","levels":[year,quarter,month,day]}
               |{"key","label","entity","kind":"columns","levels":[col,...]}]}
```
- Columns: typed from the stored data (numeric / categorical / boolean / datetime). Role must fit the type: measure needs numeric, date needs datetime, key/dimension any.
- Relationship: `from` side is written as the user thinks; normalised to (many side, one side). `one_to_many` means from is the one side. Self relationships, unknown columns, kind mismatch refused. At most ONE ACTIVE relationship between two entities (extra ones must be inactive, used by a query with `use_relationships`). Filter propagation: one side -> many side (one_to_one: both ways). Validation: no directed cycle among active relationships and no ambiguous path (two different active paths from one entity to another): refused with the entities named.
- Measures:
  - aggregate: `entity`, `agg` sum|count|count_distinct|avg|min|max, `expression` (row formula from dataprep/expr.py over the entity's columns, sum/avg/min/max) or `column` (count_distinct), optional `filters` (ask_data filter grammar on that entity).
  - metric: `entity` + `metric` = slug of an APPROVED governed metric of that entity's data source; evaluated with metrics/compute.py (only the approved version).
  - formula: `formula` over other measures (below).
- Hierarchies: date (year>quarter>month>day over one date column) or columns (country>region>city in one entity). A query names a hierarchy level instead of a column.
- Caps: 12 entities, 80 columns each, 24 relationships, 60 measures, 12 hierarchies, 120-char labels, formulas 400 chars / 60 nodes / depth 10.

## Formula grammar (own parser, no eval, node/depth caps, deadline in the evaluator)
`expr := term (+|- term)*; term := factor (*|/ factor)*; factor := -factor | NUMBER | key | [key] | FUNC(args) | (expr)`.
Division by zero gives missing, never an exception. References are measure keys; cycles refused with the chain.
Functions: abs, round(x[,n]), coalesce(a,b), min(a,b), max(a,b), safe_div(a,b) (= ratio), and the time helpers over ONE measure expression x: prev_period(x), yoy(x), ytd(x), qtd(x), mtd(x), rolling(x,n), rolling_avg(x,n), growth(x) = x/prev_period(x)-1, yoy_growth(x). Ratio of measures is plain `a / b` (a ratio of ratios is allowed because measures nest).

## Query (`resolve_query(model_spec, request, loader, limits, metrics)`)
```
{"measures":[key], "dimensions":[{"entity","column","level"?}|{"hierarchy","level"}],
 "filters":[{"entity","column","op","value"?}], "order":[{"by","direction"}], "limit":1..1000,
 "use_relationships":[id]}
```
1. Validate against the spec (coded errors, see below). Dimensions from a date column need a `level` (year|quarter|month|day): the period start is the key, shown as 2025 / 2025-Q1 / 2025-03 / 2025-03-14.
2. Each measure is decomposed into leaf aggregates (entity + aggregation + time context). A leaf belongs to its entity (the "fact" of that leaf).
3. For each leaf the engine finds the single path from its entity to every dimension / filter entity (many side -> one side, or one_to_one) over the active relationships (+ `use_relationships`). A dimension or filter that would need the opposite direction (one side -> many side) is refused as a FAN-OUT TRAP (`semantic_fanout_refused`): it would repeat the numbers of the measure table. No path: `semantic_dimension_unreachable`.
4. Join: left merges of the leaf entity's frame with only the needed columns of each one-side entity. The one-side key must be unique (else `semantic_key_not_unique` with the duplicate count: the second fan-out trap, a dirty dimension). Merge size is known before merging (left join on a unique key never grows) and capped.
5. Leaves of different entities are grouped separately at the dimension grain and merged on the dimension values (outer), so "revenue and returns by customer country" never multiplies one by the other. Formulas run on the merged table.
6. Time intelligence needs exactly one date dimension with a level (the time axis) in the request, else `semantic_time_axis_required`. Each leaf under a time function gets a window of axis periods [lo, hi] per output period (prev_period: shift 1; yoy: same period one year earlier, calendar aware; ytd/qtd/mtd: start of year/quarter/month to the period; rolling(x,n): last n periods; helpers nest, outer first). The leaf is aggregated over the rows whose period is in the window (any aggregation, distinct counts included). Axis = every period from the first to the last in the data (empty periods appear). Filters on the axis column select WHOLE periods AFTER the calculation, so yoy of a filtered year still sees the previous year. mtd needs day grain; quarter grain cannot use mtd.
7. Caps: rows loaded per entity (`semantic_max_entity_rows`, memory), `max_semantic_join_rows` rows touched in joins and windows (PlanLimits), groups 200k, periods 1500, result rows 1000, deadline (`semantic_time_limit_seconds`) checked between steps. Truncated entity inputs produce a warning.
8. Result: `{columns:[{key,label,role,unit,currency,decimals,entity}], rows, row_count, truncated, warnings:[{code,params}], explain:{...paths, leaves, windows}}`.

## Governed metrics
`kind: "metric"` measures reference approved versions; `POST .../import-metrics` adds a measure for every approved metric of the entities' data sources (idempotent, new model version). The approved version in force when the query runs is used and reported in `explain.metrics`.

## API (tag `semantic-models`, all under /api/v1, workspace member to read, editor+ to write)
- GET /semantic-models/schema (static: roles, aggregations, functions, grains, caps)
- GET|POST /workspaces/{ws}/semantic-models; GET|PUT|DELETE /workspaces/{ws}/semantic-models/{id} (PUT = new version; keep 30)
- POST /workspaces/{ws}/semantic-models/validate (a spec, nothing saved)
- POST /workspaces/{ws}/semantic-models/{id}/query
- POST /workspaces/{ws}/semantic-models/{id}/import-metrics
- GET /workspaces/{ws}/semantic-models/{id}/ask/schema, POST .../ask/run: the model as a source of the Ask-your-data DSL (see below).
Isolation: a model of another workspace is 404 under this workspace; entities must be data sources of the same workspace.
Caps in PlanLimits: `max_semantic_models` (per workspace), `max_semantic_join_rows`. Evaluation: 5 models, 5,000,000 rows. Shown on the Usage page.

## Seams
1. `pycaret_server.semantic.query.resolve_query(spec, request, loader, limits, metrics=None)`: pure (no DB, no HTTP), returns a result dict. The dashboard branch calls it per panel with its filters mapped to `filters`. `service.run_model_query(db, user, model, request)` wraps it with frame loading and caps.
2. Ask-your-data: the model is a virtual source. `semantic.ask_bridge.plan_to_request(plan, spec)` turns a DSL plan (columns named `entity.column`, aggregations `{"fn":"metric","metric":"<measure key>"}`, filters, group_by incl. date `part` as level, sort, limit) into a query request. A DataSource row of a new kind was NOT added: it touches drivers, profile, runs and uploads, and was not needed for this seam.

## Not built (by design)
No CALCULATE / arbitrary filter context, no many-to-many or bidirectional relationships, no row-level security (separate wave), no scheduled refresh of models (they read the current stored data), no SQL pushdown, no dashboards (other branch).
