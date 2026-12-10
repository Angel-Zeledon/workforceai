# Polish package P4: LLM and text features

Worktree `.worktrees/sv2-p4`, branch `feat/studio-v2-p4`, base `9530a970`. Not pushed or merged. `runs/orchestrator.py` was not touched.

## Commits
- `a8453cbe` fix(llm): treat integer IDs with gaps as ID-like; one prompt-name map per suggestion
- `bb1cf6ab` fix(text): warn on unpinned sentence-embedding models; cache vectors per fitted transformer
- `ee5dc23c` docs: release notes for polish package P4 (3 lines appended to the Studio v2 session block: 2 under Fixed, 1 under Changed)

## T34 minors (task-34-rereview-2)

**Minor 2: prompt-name map built once in the route.**
- `api/llm.py::suggest_pipeline` computes `prompt_name_map(profile_names(profile))` once and passes the same dict to `build_prompt(..., names=)` and `make_postprocess(..., names=)`.
- `profile_columns`, `build_prompt`, `sanitize_suggestion` and `make_postprocess` take an optional `names`. When it is omitted they derive it as before, so existing callers and unit tests are unchanged.
- `column_kinds` is now built from the same profile list, with no `None` filter. Profile names are always `str(col)`.
- Test: `test_suggest_pipeline_builds_the_prompt_name_map_once` counts the calls; there is exactly one, with the profile's names.

**Minor 3: integration test that statistics actually reach the prompt.**
- The `_setup` fixture gains a `visits` column: 12 distinct whole numbers over 30 rows.
- `test_suggest_pipeline_persists_validated_consultation` now asserts:
  - `visits.stats` has exactly mean/std/skew, all numeric, with mean 5.5.
  - `income` (one distinct int per row) is withheld and flagged ID-like.
  - `age` (whole numbers, all distinct, read as float64 because of gaps) is withheld and flagged ID-like.

**Minor 4: an integer ID column with NaN is treated as ID-like.**
- `_compute_dataset_profile` adds `integer_valued` per column. It is true for an integer dtype, or for a numeric column whose non-null values are all finite whole numbers.
- `pipeline_suggestion._id_like` returns true when either holds:
  - the profile's `is_id_like` is set, or
  - the column is `integer_valued` and its distinct count equals its non-null count.
- `_may_send_stats` withholds the statistics for an ID-like column unless it is a fractional float. All-distinct fractional floats keep their statistics, per the earlier ruling.
- The prompt's `is_id_like` uses the same rule.
- Cached profiles without the new field behave exactly as before.
- Tests: `test_integer_id_with_missing_values_is_treated_as_id_like` (unit) and `test_profile_marks_integer_valued_numeric_columns`.
- The tooltip already reads "ID-like integer columns", so no copy changed.

## T33 minors (task-33-rereview-1)

**Minor 1: a failed Hub lookup no longer silently leaves the pipeline unpinned.**
- `resolve_revision` calls `model_info(..., timeout=HUB_LOOKUP_TIMEOUT_S)` (10 s). If the installed `huggingface_hub` has no `timeout` keyword (`TypeError`), it retries without it.
- On any failure, or when the Hub returns no sha, it emits a `UserWarning` that names the reason and says one of two things:
  - "not pinned to a commit", or
  - "configured revision used as given".
- A local path is never looked up and never warns.
- Tests:
  - the timeout is passed;
  - the call without the keyword works;
  - the no-sha case warns;
  - the offline case warns, with or without a revision;
  - `fit` surfaces the warning.

**Minor 5: transform re-encodes on every call.**
- Each fitted transformer keeps an LRU of text → vector, capped at `EMBEDDING_CACHE_MAX_TEXTS` (8192).
  - `fit` clears it.
  - It is invalidated when `model_name`, `revision_`, `normalize`, `device` or the width changes, for example `set_params(normalize=False)`.
  - It is guarded by a lock for concurrent serving.
  - It is excluded from pickles through `__getstate__`, which copies the state, because on Python 3.11+ `object.__getstate__` returns the live `__dict__`.
- Duplicate texts within one batch are encoded once. The output is always a fresh array.
- The width check now applies to the newly encoded vectors.
- Tests:
  - texts are reused, and duplicates are encoded once;
  - mutating the output does not change the cache;
  - fit and param changes invalidate the cache;
  - the cache is bounded and not pickled, and the live instance keeps its cache after pickling;
  - `clone` starts with no cache.

**Minor 2: docs.** The module docstring now says the API process and every worker must set the same `PYCARET_TEXT_MODEL_ALLOWLIST`.

## Verification
- API: `test_llm_pipeline_suggestion.py` + `test_profile_signals.py`: **67 passed**.
- API: `test_session26.py -k profile`: **3 passed**.
- Engine: `test_steps_sentence_embeddings.py`: **35 passed, 2 skipped**. The two skipped are the opt-in real-model tests. The text extra is not installed and every test mocks it, so no model was downloaded.
- `ruff check` and `ruff format --check` pass on all 6 touched Python files.
- No web files changed, so no web checks were run. `apps/web` has no `node_modules` in this worktree.

## Concerns
- **CV folds still re-encode.** The cache belongs to one fitted instance, as the package asked, so CV folds, which are clones, still encode their texts. A process-level cache keyed by (model, revision, normalize, text) would be needed for that.
- **Wider ID rule.** A whole-number measurement whose non-null values are all distinct is now withheld. An example is a salary in whole dollars with a gap. This is the same rule an int64 column without gaps already followed.
- **Possible conflicts with parallel packages.** The release-note lines are appended to shared sections (Fixed and Changed) that parallel packages also append to. Expect trivial merge conflicts there.
- **Web type not updated.** The web `DatasetColumn` type does not declare the new `integer_valued` field. The web ignores it, and no web files were touched.
- **Real-model test still not run.** `PYCARET_RUN_TEXT_MODEL_TESTS=1` still needs one run on a machine with the extra. It would also check the real `model_info(timeout=)` keyword.
