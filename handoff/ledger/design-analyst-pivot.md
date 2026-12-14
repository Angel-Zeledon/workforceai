# design-analyst-pivot: pivot tables and no-code exploration (WAVE ANALYST, 2026-12-13)

Branch `feat/studio-v2-analyst-pivot` (worktree `sv2-analyst-pivot`, base `feat/studio-v2-enterprise` 5cda8dc68).
Goal: a data analyst slices a dataset (rows x columns x measures) without writing code or paying for a BI tool.
Clean-room: our own spec, our own pandas code. Not a general BI product (positioning: DS/MLE platform, no dashboards).

## Decision: sit beside the Ask DSL, share its pieces
The Ask plan (`ask_data/dsl.py`) is flat: group_by <= 3, no column dimension, no totals, no percentages. A pivot needs a
second axis, so extending the plan would break every stored plan and the LLM prompt. New package `pycaret_server/pivot/`
reuses from Ask: the filter grammar (`dsl.validate_filters`, new tiny public wrapper), the executor loader / column
classification (`executor.prepare`), `_filter_mask`, row/memory/time limits, and the governed metrics
(`metrics.compute.evaluate`). Existing plans are untouched.

## Spec (version 1, strict, unknown keys rejected). `kind` picks the shape.
```
pivot:           {"kind":"pivot","rows":[dim],"columns":[dim],"measures":[m],"filters":[f],
                  "sort":{"by":"label"|<measure alias>,"direction":"asc|desc"},
                  "totals":{"rows":true,"columns":true,"subtotals":false},
                  "percent_of":null|"row"|"column"|"total","chart":{"type":...}}
dim:             {"column","bucket"?:day|week|month|quarter|year (date) | "part"?:year..hour (date) |
                  "bins"?:2..50 | "bin_width"?:>0 (numeric), "top_n"?:1..50,"top_by"?:<measure alias>,
                  "other"?:true,"other_label"?}
measure:         {"fn":sum|mean|median|min|max|count|nunique,"column"?,"as"?}
                 {"fn":"ratio","numerator":{fn,column?},"denominator":{fn,column?},"as"?}
                 {"fn":"metric","metric":<approved slug>,"as"?}
segment_compare: {"kind":"segment_compare","segments":[{"name","filters"},{...}],"rows":[dim],"measures":[m],"filters":[f]}
cohort:          {"kind":"cohort","entity","date","period":month|week|quarter,"periods":1..24,
                  "value"?:{"fn":"sum","column"},"percent":true,"filters":[f]}
funnel:          {"kind":"funnel","entity","date"?,"steps":[{"name","filters":[f]}] (2..10),"filters":[f]}
```
Limits: rows <= 3 dims, columns <= 2, measures <= 6, filters <= 8, steps <= 10, cohort periods <= 24.

## Math (all by our code, never eval)
* Every dimension becomes integer codes plus labels (natural order: dates chronological, numbers numeric, text
  alphabetical; "(empty)" and "Other" always last). Grouping is on the codes, so NaN keys never break a tuple.
* Date buckets: day, week (Monday start), month, quarter, year via pandas periods; labels `2025-01-06`, `2025-01`,
  `2025-Q1`, `2025`. Numeric bins: equal-width count or fixed width, label `lo to hi`.
* Top-N with "Other": members ranked by a measure (first by default); the rest are merged into one group BEFORE
  aggregating, so Other's mean / median / distinct count are correct (not sums of cells). `other:false` drops them.
* Totals are aggregated from the rows at their own level (grand, row totals, column totals, subtotals), never
  summed from cells: means, medians, distinct counts and ratios are right. Ratio = sum-of-numerator / sum-of-denominator
  at that level; a zero denominator is empty, not infinity.
* Percent of row / column / total divides a cell by the total at that level; only additive measures (sum, count)
  take it, other measures stay as they are and the result says which (`measures[].percent`).
* Empty data returns an empty grid (headers, no rows), not an error. NaN and inf become null.
* Caps: row cap and memory cap of the loader (`ask_max_rows`, `ask_max_memory_mb`), deadline checked between steps
  (`ask_time_limit_seconds`), cells cap (`PlanLimits.max_pivot_cells`, evaluation 20 000, hard ceiling 200 000):
  members(rows) x members(columns) x measures is checked BEFORE aggregating (code `pivot_too_many_cells`). A dimension
  with more distinct members than the cap needs top_n (`pivot_dimension_too_wide`).

## Output
```
{"kind","row_dims":[{label,column,kind}],"header_levels":[[{label,span}]],"leaves":[{"id","measure","total"}],
 "rows":[{"type":"data|subtotal|total","keys":[...],"cells":[value|null...]}],
 "measures":[{alias,fn,percent,unit?}],
 "chart":{"x":[..],"x_kind":"date|number|category","series":[{name,values}],"suggested":"line|bar|stacked_bar",
          "truncated_series":false},
 "meta":{"input_rows","matched_rows","truncated_input","elapsed_ms","cells","metrics":[...]}}
```
`header_levels` is the header tree flattened per level with colspans (render directly); `leaves` align with `cells`.

## API (tag `pivot`)
```
GET    /workspaces/{ws}/datasets/{id}/pivot/schema   columns, kinds, buckets, approved metrics, limits
POST   /workspaces/{ws}/datasets/{id}/pivot          {"spec"} -> result   (read scope; computes, stores nothing)
GET    /workspaces/{ws}/pivots?data_source_id=       saved pivots
POST   /workspaces/{ws}/pivots                       {name,data_source_id,spec} (writers; cap max_saved_pivots)
GET|PATCH|DELETE /workspaces/{ws}/pivots/{pid}       owner or workspace admin edits / deletes
POST   /workspaces/{ws}/pivots/{pid}/run             run a saved pivot on its dataset now
```
`{id}` is a data source id (what the UI calls a dataset; same id as `/datasets/{id}/plots/eda`). Same concurrency slot
and rate limit as Ask. Saved pivots are specs only (no results stored, so nothing stale). Audit: `pivot.create|edit|delete`.

## Data model (migration after a8c2e4f6b1d3)
`saved_pivots`: id, workspace_id CASCADE, data_source_id CASCADE, name (unique per workspace + data source),
owner_id SET NULL, spec JSON, created_at, updated_at.

## Limits (PlanLimits, evaluation defaults, none when billing is off)
`max_pivot_cells` 20 000 (ceiling 200 000), `max_saved_pivots` 50. Errors name the cap and what to change.

## Not built
No dashboards, no cross-source joins, no calculated fields beyond the governed metrics and ratios, no LLM in the
loop, no column subtotals, no funnel breakdown by dimension, no scale-dataset (out-of-core) execution yet (seam:
the loader `api.ask_data._prepare`; a later step can route a partitioned source through DuckDB with the same spec).
