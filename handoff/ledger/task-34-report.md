# Task 34 report: Pipeline assistant (LLM, advisory)

**Status:** DONE (resumed from interrupted WIP). Not pushed, not merged.
Worktree `.worktrees/sv2-t34`, branch `feat/studio-v2-t34`, base `ac7fbb2b`.

## Commits

- `660471b9` feat(api): advisory LLM pipeline assistant for Pipeline Studio
- `4562f574` feat(web): pipeline assistant panel on the Pipeline Studio Transforms step

## Design

### API
- `POST /api/v1/llm/suggest-pipeline {pipeline_spec_id}`: resolves spec -> experiment (task, target) -> data source, takes the existing `dataset_profile`, and builds the prompt in `llm/consultations/pipeline_suggestion.py`. The prompt carries only column name, dtype, kind, missing %, unique, cardinality %, constant/ID-like flags, numeric min/max/mean/std/skew, row count, task, target, plus the step catalogue (`list_steps`) and the model catalogue (`model_cards(task)`). No rows, sample values, top values or histograms. Goes through `LLMRouter.consult` as type `pipeline_recommendation`.
- Validation happens before persistence, through a new `ConsultationContext.postprocess` hook in the router. `sanitize_suggestion` drops and flags (as `risk_flags` entries): unknown step kinds, unknown columns, the target column, unknown or invalid step params (`_check_value`), steps the schema simulation rejects (wrong dtype, column already consumed; via `simulate_schema` with column kinds), unknown algorithm ids, unknown or invalid hyperparameters and invalid tuning (`validate_model_selection`), duplicates, and over-long lists. It never raises; steps get fresh ids and `enabled: true`. The persisted `generated_config_json` is the validated `{steps, algorithms}`.
- Provider failure: the router now raises `ConsultationFailed(RuntimeError)` carrying the persisted row. The new endpoint returns that row with `error` set (200). The other endpoints still catch `RuntimeError` and return 502, so they are unchanged.
- `POST /api/v1/llm/consultations/{id}/decision {decision: accepted|rejected}`: writes `response_json.decision = {status, decided_by, decided_at}` for audit only. Both routes require an editing role (admin roles, ml_engineer, data_scientist, member), the same set connections and templates use.
- Nothing is written to the spec and nothing runs.

### Web
- `PipelineAssistantPanel` is a collapsible card at the top of the Transforms canvas column, above Recommendations. It is hidden unless `GET /workspaces/{id}/llm/settings` returns an enabled setting with `has_api_key`.
- Header: Sparkles icon, title, InfoTooltip explaining the privacy contract, and a "Suggest a pipeline" button (Wand2) that changes to "Suggest again" after the first suggestion.
- Body: reasoning summary, suggested action, risk-flag pills, then a diff of Steps and Algorithms against the editor state (Plus = added, Minus = removed with strikethrough, Equal = unchanged; colours use success/danger tokens with dark variants). It also shows Accept / Reject, the provider error with Retry, and an empty-suggestion state with no Accept.
- Accept calls `onApply` with the suggested steps (an identical current step keeps its block id) and, when algorithms were suggested, a `compare` selection built with `selectionFromEntries`. This changes local edit state only, so the page shows "unsaved changes" and the user still Saves (new version) and Executes. Reject changes nothing. Both are recorded with `recordDecision`.
- Pure helpers live in `PipelineAssistant.helpers.ts`: `readSuggestion`, `stepKey`, `diffSteps`, `currentAlgorithmIds`, `diffAlgorithms`, `applySuggestion`.

## Tests

- `services/api/tests/test_llm_pipeline_suggestion.py`: **14 passed**. 9 unit tests: sanitizer happy path, unknown step kind, unknown columns and target, step with no valid columns, unknown/invalid step params, dtype mismatch, unknown algorithms and params, garbage input, and the prompt privacy check. 5 integration tests with the fake provider: persisted validated consultation with spec unchanged, no provider gives 400, unknown spec gives 404, provider failure returns the audited error, and the decision endpoint (accepted, 422, 404).
- Regression: `test_llm.py` **9 passed**, `test_llm_advisories.py` **6 passed**.
- Ruff check and ruff format are clean on all touched Python files.
- `PipelineAssistantPanel.test.tsx`: **10 passed**. Hidden with no provider, hidden without a key, suggest/diff/never auto-applies, Accept, Reject, provider error with Retry, empty suggestion, and 3 helper tests.
- `PipelineStudio.test.tsx`: **27 passed** (2 new: hidden without a provider; Accept edits the canvas locally with no PATCH and no execute). `PipelineStudio.linkedDataset.test.tsx`: **1 passed**.
- `npm run typecheck` is clean. ESLint is clean on the touched web files.
- Full suites were not run, per the memory constraint. `npm run build` was not run.

## Concerns

- The web `node_modules` was temporarily a junction to `.worktrees/studio-v2/apps/web/node_modules` (identical `package.json` and lockfile). It was removed afterwards, so this worktree has no `node_modules` now.
- `suggest-pipeline` returns 200 with `error` set when the provider fails, while the older consultation endpoints return 502. This is deliberate, so the UI can show the audited row, but it is inconsistent.
- The decision is stored inside `response_json`; there is no dedicated column and no migration. A decision can be overwritten by a later call.
- The settings check is client-side UX only. The server still returns 400 when no provider is configured.
- The profile is computed on each suggestion call. For large data sources this costs the same as opening the EDA profile.
- The diff compares steps by kind, sorted columns and params, so reordering alone shows as unchanged in the diff. Accept still applies the suggested order.

## Release-note text (already appended under "Session 2026-11-11 — Studio v2 / Added")

- `ADDED` — **Pipeline assistant (LLM, advisory).** `POST /api/v1/llm/suggest-pipeline` sends a Pipeline Studio spec's dataset *profile* (column names, dtype kinds, missing %, cardinality, numeric summary stats, target, task; never rows, sample values, top values or histograms) plus the step and algorithm catalogues through the existing `LLMRouter`, and persists a `pipeline_recommendation` `LLMConsultation` whose `suggested_config_json` is `{steps, algorithms}`. The model output is untrusted: it is re-validated against the engine step registry and the model catalogue, and each dropped item is recorded as a risk flag. `POST /api/v1/llm/consultations/{id}/decision` records accept/reject for audit. Nothing is saved to the spec and nothing runs.
- `ADDED` — **"Suggest a pipeline" in the Pipeline Studio Transforms step.** Rendered only when the workspace has an enabled LLM provider with a key. Shows reasoning, suggested action, risk flags and a steps/algorithms diff; Accept replaces the local edit state only (the user still Saves and Executes); Reject changes nothing.

## Fix round 1

**Commit:** `a7a06890` fix(llm): pipeline assistant privacy and validation hardening (review round 1). FIX_BASE `4562f574`.

### Addressed
- **Important 1, privacy:** `profile_columns` no longer sends `min`, `max` or any quantile for any column. Numeric columns that are not ID-like send only `mean`, `std` and `skew` (`NUMERIC_STATS_IN_PROMPT`). ID-like columns send no `stats` at all. The module docstring, the route docstring and the InfoTooltip copy now state exactly what is sent and what is not. New test `test_build_prompt_sends_no_extremes_and_no_stats_for_id_like_columns` checks that the min, max, median and quartile values of a salary column, and the min, max and mean of an ID-like account-number column, do not appear in the prompt, and that the prompt has no `"min"` or `"max"` keys. The integration test also asserts no `"min"`/`"max"` in the persisted prompt.
- **Important 2:** the `docs/revamp/release_notes_pycaret4.md` edit is reverted (`git diff ac7fbb2b -- docs/` is empty). The release-note text stays in this report only.
- **Decision route:**
  - Returns 400 unless the consultation is `type == "pipeline_recommendation"` with no `error`.
  - Returns 409 when a decision already exists, so the first decision can never be overwritten. The row is selected `with_for_update` (a no-op on SQLite, row lock on PostgreSQL).
  - The decision is still stored in `response_json["decision"]`, which the ruling allows now that it is guarded.
- **Column caps:** each column name is capped at 120 characters in the prompt (`prompt_column_name`, with a `...` suffix). The sanitizer maps a shortened name back to the real one, so suggestions on long-named columns still validate. The target name is capped the same way. The prompt keeps at most 200 columns and now reports `columns_total`.
- **Empty column scope:** a suggested step with `columns: []` is dropped and flagged `step_dropped_no_columns: <kind>`.
- **Free-form params:** `_free_param_ok` runs after `_check_value`:
  - STRING: a scalar or None; strings up to 200 characters.
  - LIST: up to 50 scalars, each inside `choices` when choices exist.
  - COLUMN / COLUMNS: known, non-target columns.
  - UNKNOWN with a dict default (`rename_columns.mapping`): keys are known, non-target columns; values are non-empty strings up to 120 characters and not the target.
  - Other UNKNOWN params: a scalar or None.
  - Anything that fails is dropped and flagged `invalid_param_dropped`.
- **Authorization tests:** `test_viewer_and_non_member_get_403[viewer|None]` covers a viewer and a non-member on both routes, and checks that no decision was written.
- **Conventions:**
  - The "Six endpoints" docstring now lists every route.
  - `_require_editor(user: User, ...)` and `make_postprocess(...) -> Callable[[LLMAdvice], LLMAdvice]` are annotated.
  - The `suggest_pipeline` docstring documents the 200-with-error contract (clients must check `error`; no provider is still 400).

### Open (left as ruled)
- The editor-role set is still duplicated (`_EDIT_ROLES` alongside `SQL_RUN_ROLES` / `_WRITE_ROLES`).
- The consultation module still imports the private `_check_value` / `HTTPException`, and `suggest_pipeline` still calls the private `_data_source_ids` and the `dataset_profile` route function.
- 200-with-error is kept for provider failures, as ruled, and is now documented.
- The decision has no dedicated column.

### Tests (run one file at a time)
- `services/api/tests/test_llm_pipeline_suggestion.py`: **22 passed**, up from 14. New tests:
  - no extremes and no ID-like stats
  - long-name cap with round-trip validation
  - column-count cap
  - empty column scope dropped
  - free-form param checks
  - decision guards (wrong type or errored gives 400, second decision gives 409)
  - viewer and non-member 403 (parametrised)
- `apps/web/src/components/PipelineAssistantPanel.test.tsx`: **10 passed** after the copy change. ESLint is clean on the panel file.
- Ruff check and ruff format are clean on the touched Python files.
- `test_llm.py` and `test_llm_advisories.py` were not re-run: the router is untouched in this round, and the `llm.py` changes only touch the new routes, the module docstring and imports.
- The web `node_modules` junction was created only for the vitest run and removed afterwards.

## Fix round 2

**Commit:** `39b84464` fix(llm): withhold value-revealing stats, unique prompt column names (review round 2). FIX_BASE `a7a06890`.

### Addressed
- **A. Stats that solve back to cell values:**
  - New `_may_send_stats(column, rows)` gate. `mean` / `std` / `skew` go out only when all of these hold:
    - the column's kind is `numeric`;
    - it is not `is_constant`;
    - it has at least 6 distinct values (`MIN_DISTINCT_FOR_STATS`, i.e. 5 or fewer withhold);
    - it has at least 20 non-null rows (`MIN_NON_NULL_FOR_STATS`, computed as `rows - missing`; an unknown row count counts as too few).
  - The ID-like rule is narrowed per the ruling. Stats are withheld only for ID-like columns whose dtype is not float. An all-distinct float column (price, income) is a normal continuous feature, so it keeps its stats if it passes the rules above.
  - Tests:
    - `test_build_prompt_withholds_stats_that_solve_back_to_cell_values`: a constant column, a two-valued code column, a 0/1 flag, a five-valued column and a sparse column (11 non-null rows) send no `stats` and none of their values. An ordinary column and an all-distinct float column keep stats.
    - `test_build_prompt_withholds_stats_without_a_row_count`.
    - The existing ID-like integer test still passes.
  - The module docstring and the InfoTooltip copy now list exactly which statistics are withheld.
- **B. Colliding shortened names:**
  - `prompt_name_map(names)` replaces `prompt_column_name`. Short names are sent as-is. A long name becomes `<first 110 chars>...#<index>`, and the tag is extended with `#<index>` until it collides with no real name and no other prompt name, so the map is one-to-one. `build_prompt` (columns and target) and `sanitize_suggestion` derive it from the same profile-ordered list; `column_kinds` is built in profile order by the route.
  - The sanitizer resolves through a single lookup of real name plus prompt name. Any string that maps to more than one column is dropped and flagged `ambiguous_column_dropped`. This is defensive, because the construction is one-to-one. The old bare-prefix form matches nothing and is flagged `unknown_column_dropped`.
  - COLUMN / COLUMNS params and `rename_columns.mapping` keys go through the same resolver and are stored under the real column name (`_free_param` now returns the normalised value).
  - Tests:
    - `test_colliding_long_names_get_unique_prompt_names_and_resolve_one_to_one`: two long survey-style headers share a 120+ character prefix, plus a real short column named exactly like the first one's shortened form. The three prompt names are unique, map back one-to-one, and the bare prefix is dropped.
    - `test_column_params_resolve_prompt_names`: a rename mapping keyed by a prompt name is stored under the real name.

### Open / noted
- **SQLite decision race:** `with_for_update` is a no-op on SQLite, so two concurrent decision calls can both pass the 409 check, and the last one wins. Left as is per the ruling, since PostgreSQL is the production database and the row lock works there.
- Still open from round 1, as ruled: the duplicated editor-role set, the private-helper imports, and no dedicated decision column.

### Tests (one file at a time)
- `services/api/tests/test_llm_pipeline_suggestion.py`: **26 passed** (22 before, plus 4 new).
- `apps/web/src/components/PipelineAssistantPanel.test.tsx`: **10 passed** after the copy change. ESLint is clean on the panel file. The `node_modules` junction was created for the run and removed afterwards.
- Ruff check and format are clean on both touched Python files.
