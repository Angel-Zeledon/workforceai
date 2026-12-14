# Task 34 re-review 2: fix round `a7a06890..39b84464`

Scope: the fix-round diff (431 lines, read in full) and the "## Fix round 2" notes in `task-34-report.md`. I made no changes and ran no tests. I did three focused checks outside the diff:
- No references to the removed `prompt_column_name` remain in `services/` or `apps/web/src`.
- The profile's `shape.rows` is a Python `int` (`data_sources.py:660`, `int(df.shape[0])`), so the `isinstance(rows, int)` check does not silently withhold every statistic.
- The `unique` / `missing` fields in the profile are Python ints (`data_sources.py:694-696`).

### Spec Compliance
- ✅ Spec compliant. The original scope is unchanged, and this round adds no regressions to it.
- ⚠️ Not verified from the diff: the claimed 26 API tests and 10 web tests passing. I did not re-run them.

### Must-fix A (statistics that solve back to cell values): fixed
`_may_send_stats` (diff lines 97-116) lets `mean` / `std` / `skew` out only when all of these hold:
- the column kind is `numeric`;
- it is not `is_constant`;
- it has at least 6 distinct values (`MIN_DISTINCT_FOR_STATS = 6`, so 5 or fewer are withheld);
- the row count is an `int` and there are at least 20 non-null rows (`rows - missing`).

ID-like columns are withheld only when their dtype is not float (`_is_float_dtype` also covers nullable `Float64`), so all-distinct float features keep their stats, as ruled.

Why the thresholds are enough:
- With at least 6 distinct values and at least 20 non-null rows, three moments give 3 equations against at least 11 unknowns (6 values plus 5 proportions). They cannot be solved back to exact cells.
- The one-row case was already covered: the profile marks a column ID-like when `unique == n_rows`, and ID-like integer columns are withheld.

Tests:
- `test_build_prompt_withholds_stats_that_solve_back_to_cell_values` covers a constant column, a two-valued code column, a 0/1 flag, a 5-valued column and a sparse column (11 non-null rows). It asserts that none of their values appear, and that an ordinary column and an all-distinct float keep their stats.
- `test_build_prompt_withholds_stats_without_a_row_count` covers a missing row count.

The docstring and the InfoTooltip copy were updated.

### Must-fix B (colliding shortened names): fixed
`prompt_name_map` (diff lines 66-90) behaves as follows:
- Short names are kept as they are.
- A long name becomes `name[:110] + "...#<index>"`. The `#<index>` tag is extended until the result collides with no real name and no prompt name already used, so the map is one-to-one by construction.
- `build_prompt` (both `columns` and `target`) and `sanitize_suggestion` derive the map from the same ordered name list. The route builds `column_kinds` in profile order, and profile names are always `str(col)`, so the two lists match.

Resolution in the sanitizer (diff lines 264-276):
- It builds one lookup of real name plus prompt name to the set of real columns.
- A string that matches more than one column is dropped with `ambiguous_column_dropped`. This is a defensive guard; the construction should make it unreachable.
- The old bare-prefix form matches nothing and is flagged `unknown_column_dropped`.

Column parameters: COLUMN / COLUMNS params and the `rename_columns.mapping` keys now go through the same resolver. They are stored under the real name and still reject the target (`_free_param`, diff lines 167-247). This also closes re-review-1 Minor #1.

Tests:
- `test_colliding_long_names_get_unique_prompt_names_and_resolve_one_to_one` uses survey-style headers sharing a 120+ character prefix, plus a real short column whose name equals the naive shortened form. It checks the three prompt names are unique, map back one-to-one, and that the bare prefix is dropped.
- `test_column_params_resolve_prompt_names` checks a rename mapping keyed by a prompt name is stored under the real name.

### Regressions
None found.
- The web change is tooltip copy only.
- Every step-validation path that used `_resolve_column` / `_free_param_ok` now goes through `resolve` / `_free_param`, which return the normalised value or the `_INVALID` sentinel.
- The "unknown" flag is suppressed when the "ambiguous" flag is raised, so the same column is not flagged twice.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
None.

#### Minor (Nice to Have)
1. **The tooltip overclaims about ID-like columns.**
   - Where: `apps/web/src/components/PipelineAssistantPanel.tsx`, InfoTooltip (diff lines 12-15).
   - What: it says statistics of "ID-like columns" are never sent. Since this round, all-distinct float columns, which the profile labels ID-like, do send mean/std/skew. The module docstring correctly says "ID-like integer columns".
   - Fix: change the copy to "ID-like integer columns", or "identifier columns".
2. **The prompt names depend on two lists staying identical.**
   - Where: `pipeline_suggestion.py`, `prompt_name_map`.
   - What: the `#<index>` tag comes from position. Prompt-side and sanitizer-side names agree only while `[c["name"] for c in profile["columns"]]` and `list(column_kinds)` stay in the same order with the same length. Today that holds, because the route builds `column_kinds` from the profile in order and the profile cannot hold duplicate labels.
   - Risk: a future caller that builds `column_kinds` differently would silently shift tags onto the wrong column.
   - Fix: compute the map once in the route and pass it to both `build_prompt` and `make_postprocess`.
3. **No integration test shows that statistics are actually sent for a qualifying column through the real profile.** The fixture's `age` column (25 non-null, about 25 distinct) qualifies, but nothing asserts it. A test would catch type drift, for example `rows` becoming a numpy int, which would silently withhold every statistic.
4. **An integer ID column with a missing value is still treated as an ordinary feature.**
   - What: pandas turns an integer ID column with any missing value into `float64`, and `nunique(dropna=True) < n_rows`, so the column is neither ID-like nor withheld. Its mean/std/skew go out.
   - Risk: this reveals an approximate range, not a cell value. Low risk; noted only.

### Assessment
**Task quality:** Approved

**Reasoning:** Both must-fixes are done correctly and have targeted tests. Statistics that could be solved back to a cell value are withheld. Prompt column names are unique and map back one-to-one, and column parameters and rename keys go through the same resolver. What remains is wording in one tooltip, a position-dependence that is safe today, and test coverage.

**Must-fix list:** none.
