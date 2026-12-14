# Task 34 re-review 1: fix round `4562f574..a7a06890`

Scope: the fix-round diff (599 lines, read in full) and the "## Fix round 1" notes in `task-34-report.md`. I made no changes and ran no tests. I did one focused check outside the diff: how the profile builder classifies columns (`services/api/pycaret_server/api/data_sources.py:692-722`), because the mean/std/skew question depends on it.

### Spec Compliance
- ✅ The original scope is still compliant, and this round adds no regressions to it.
- ⚠️ Not verified from the diff: the claimed counts of 22 API tests and 10 web tests passing. I did not re-run them.

### Status of the previous findings

**Important 1 (min/max privacy): partially fixed. A residual leak remains (New Important A below).**
- What is fixed:
  - min, max and quantiles are gone for every column (`pipeline_suggestion.py`, `NUMERIC_STATS_IN_PROMPT = ("mean", "std", "skew")`).
  - ID-like columns get no `stats` at all.
  - The docstring, the route docstring and the InfoTooltip are updated.
  - A new test, `test_build_prompt_sends_no_extremes_and_no_stats_for_id_like_columns`, checks the raw values are absent, and the integration test checks there are no `"min"` / `"max"` keys.
- Single-row datasets are safe. The profile sets `is_id_like = unique == n_rows and n_rows > 0` (`data_sources.py:719`), so with one row every column is ID-like and sends no stats.
- What still leaks: constant and two-valued numeric columns (details in A).

**Important 2 (docs revert): fixed.**
- The fix diff restores `docs/revamp/release_notes_pycaret4.md` to blob `1bb3a71d`. That is the same blob as base `ac7fbb2b` (the original diff went `1bb3a71d..bdf05d17`), so the net change under `docs/` is empty.

**Previous Minors:**
1. **200-with-error contract:** kept as ruled and now documented in the `suggest_pipeline` docstring. Closed.
2. **Decision route:** fixed.
   - It returns 400 unless the row is a `pipeline_recommendation` with no `error`, and 409 on a second decision. Both are tested: `test_decision_only_on_successful_pipeline_suggestions` and the 409 assertion added to `test_record_decision`.
   - The row is selected `with_for_update`; the role check runs before the type check, so the row's type is not revealed to someone without access.
   - Storing the decision in `response_json` stays, as ruled.
3. **Free-form params:** fixed. `_free_param_ok` covers STRING / LIST / COLUMN / COLUMNS / UNKNOWN, and the rename `mapping` rejects the target as both key and value. Tested.
4. **Empty column scope:** fixed. The step is dropped and flagged `step_dropped_no_columns`. This is correct because an empty scope compiles to a no-op `ColumnTransformer`.
5. **Column-name length:** capped at 120 characters, with `columns_total` added. However, the way shortened names are mapped back is wrong when two names collide (New Important B).
6. **Authorization tests:** fixed. `test_viewer_and_non_member_get_403[viewer|None]` covers both routes and checks that no decision was written.
7. **Conventions:** the `User` annotation, the `Callable` return type and the endpoint list are fixed. The duplicated role set and the private imports stay open, as ruled.
8. **Stale "Six endpoints" docstring:** fixed.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
**A. mean/std/skew still reveal raw values for constant and two-valued numeric columns.**
- Where: `services/api/pycaret_server/llm/consultations/pipeline_suggestion.py`, `profile_columns` (fix diff lines 206-209).
- What the profile does: it labels every pandas numeric dtype `kind = "numeric"`. Only real `bool` dtype becomes `boolean`, so 0/1 or two-code integer columns stay numeric. `is_constant = unique <= 1` and `is_id_like = unique == n_rows` (`data_sources.py:698-719`). Stats are suppressed only for ID-like columns.
- Constant column (`unique == 1`, more than one row):
  - `mean` is the single value and `std` is 0.
  - So a constant `branch_code = 40213` or `tenant_id` is sent literally.
- Two-valued column (`unique == 2`) with values a and b, where p is the share of rows holding b:
  - Skew is `(1 - 2p) / sqrt(p(1 - p))`, so skew alone gives p.
  - Mean is `a + p(b - a)` and std is `|b - a| * sqrt(p(1 - p))`. Once p is known, these two give a and b.
  - So both raw values are recoverable to 4-decimal precision, and the row count is in the prompt.
- Why it matters: the copy this round added makes an absolute promise. The InfoTooltip now says "It never sends rows, individual values …", and the module docstring says "never carries … sample values". Both are false for these columns.
- Fix:
  - Send no `stats` when `is_constant`, or when `unique` is at most a small k (for example 5), or when the number of non-null rows is below a floor (for example 20).
  - Optionally send only `skew` for those columns, or nothing.
  - Add a test with a constant column and a two-valued column whose values do not appear in the prompt.

**B. When two shortened column names collide, a suggestion silently maps to the wrong column.**
- Where: `pipeline_suggestion.py`, `prompt_column_name` and the alias map in `sanitize_suggestion` (fix diff lines 181-185 and 290-295).
- What happens: `prompt_column_name` keeps the first 120 characters and adds `...`. The alias map uses `setdefault` (first real column wins), and then real names overwrite aliases.
- Case 1: two real columns share their first 120 characters.
  - This is common in survey exports, where the question text is the header and only the option suffix differs.
  - Both columns appear in the prompt under the same name.
  - Any suggestion naming that alias resolves to the first column, and the second column can never be targeted.
- Case 2: a real column's exact name equals another column's shortened form.
  - The shortened name resolves to the short real column instead of the long one.
- Why it matters:
  - The prompt itself is ambiguous: the LLM sees duplicate names.
  - The sanitizer then turns the ambiguity into a confident, unflagged choice.
  - The panel's diff shows the full real name, so a wrong column whose name differs only after 120 characters is easy to miss on Accept.
- Fix:
  - Make each prompt name unique. For example, add a disambiguator to every shortened name (`name[:110] + "...#<index>"`), and also whenever a shortened name equals another real name.
  - Resolve by exact lookup in a bijective map.
  - Defensively, drop and flag (`ambiguous_column_dropped`) any alias that maps to more than one real column.
  - Add a test with two 400-character names sharing a 120-character prefix.

#### Minor (Nice to Have)
1. **COLUMN / COLUMNS params and rename `mapping` keys accept only real names, not the prompt aliases.**
   - Where: `_free_param_ok` (fix diff lines 256-273).
   - What: a valid suggestion for a long-named column is dropped as `invalid_param_dropped`, while the step's `columns` field does resolve aliases.
   - Severity: the behaviour is conservative and safe, but inconsistent. Route these checks through the same resolver once B is fixed.
2. **The ID-like rule also strips stats from ordinary continuous columns (consequence of the ruling).**
   - What: `is_id_like` is `unique == n_rows`, which is typical of continuous float features such as income or price with no repeated values. Those columns now send no mean/std/skew, so the LLM cannot judge skew or the need for scaling.
   - Severity: this follows the controller ruling, so it is not a defect here. Suggestion for the controller: apply the ID-like suppression only to integer and object dtypes, or keep `skew` for float columns.
   - In the other direction, an integer account-number column with one duplicate or one missing value is not ID-like, so its mean/std still go out. That is an approximate range, not a cell value; low risk.
3. **On SQLite, two concurrent decision calls can both pass the 409 check.** `with_for_update` is a no-op there, so the last write wins. This is acceptable for an audit flag. The behaviour is correct on PostgreSQL.

### Assessment
**Task quality:** Changes requested

**Reasoning:** This round fixes the min/max leak, reverts the docs edit, and closes every previous Minor, all with good tests. Two problems remain. Constant and two-valued numeric columns still reveal their exact values through mean, std and skew, which contradicts the new "never sends individual values" copy. And when shortened column names collide, a suggestion can silently target the wrong column.

**Must-fix list:**
1. (A) Suppress `stats` for constant, low-cardinality (for example `unique` of 5 or fewer) and low-row-count numeric columns, and add a test.
2. (B) Make prompt column names unique and resolve them through a one-to-one map, dropping and flagging ambiguous aliases; add a collision test.
