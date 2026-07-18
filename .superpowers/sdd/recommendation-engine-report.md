# Sub-project C — Deterministic Recommendation Engine — Final Report

Status: **complete**
Worktree: `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\recommendation-engine`
Branch: `feature/recommendation-engine` (branched from `main` @ `4d753421`)

## What was built

1. **Design doc** —
   `docs/superpowers/specs/2026-07-18-recommendation-engine-design.md`
2. **Implementation plan** —
   `docs/superpowers/plans/2026-07-18-recommendation-engine.md`
3. **Engine module** —
   `packages/engine/pycaret/steps/recommender.py`
   - `recommend_steps(profile: dict) -> list[dict]`, pure function, no
     I/O, no database, no LLM.
   - Covers all 8 rules named in PORPUSE.md §6 plus one bonus rule
     (drop ID-like columns): drop constant columns, drop ID-like
     columns, drop highly-correlated columns (reuses the existing
     `correlation_removal` step as-is), numeric imputation (median),
     categorical imputation (most-frequent), One-Hot Encoding for low
     cardinality, Frequency Encoding for high cardinality, RobustScaler
     for outlier-heavy numeric columns, StandardScaler for
     approximately-normal numeric columns, PCA for hundreds of
     variables.
   - Every recommendation carries `step` (the exact
     `{id, type, columns, params, enabled}` shape `PipelineSpec.steps_json`
     already uses), a stable `rule` name, and a Spanish `reasoning`
     string that names the specific column(s) and the specific
     stat/threshold that triggered it.
   - Output is pipeline-ordered: structural drops → imputation →
     encoding → scaling → PCA, so a naive "accept everything" produces
     a runnable pipeline.
4. **Engine tests** — `packages/engine/tests/test_recommender.py`
   (21 tests: one per rule, exclusion interactions, edge cases —
   `correlations: None`, all-missing column, constant+id-like overlap
   — and one pipeline-ordering test).
5. **Server route** —
   `services/api/pycaret_server/api/recommendations.py`:
   `GET /api/v1/data-sources/{data_source_id}/recommendations`.
   Follows the exact auth/lookup pattern used across
   `data_sources.py`/`pipeline_specs.py` (`_require_access`), and
   delegates to `data_sources.dataset_profile()` in-process (plain
   function call, same CSV/driver reading, same profile cache) for the
   profile, then to `recommend_steps()` for the rules. Zero
   duplication of I/O logic; `data_sources.py` itself is untouched
   except being imported from.
6. **Schema** — `RecommendationResponse` added to
   `services/api/pycaret_server/api/schemas.py` (envelope only —
   `recommendations` items stay plain dicts, matching how
   `PipelineSpecResponse.steps` is already typed, since the step shape
   is engine-owned).
7. **Router mount** — `services/api/pycaret_server/app.py` imports +
   mounts `recommendations.router` alongside `pipeline_specs`/
   `pipeline_steps`.
8. **Server integration test** —
   `services/api/tests/test_recommendations_api.py` (3 tests): uploads
   an engineered CSV (constant column, ID-like column, outlier-heavy
   numeric column, low-cardinality categorical column, high-cardinality
   categorical column) through the real upload endpoint, hits the new
   route, and asserts each expected rule fires with the right columns +
   non-empty reasoning; plus a 404-for-unknown-id test and an
   auth-required test.

## Design decision worth flagging

Chose to implement the recommender **engine-side** as pure functions
(`packages/engine/pycaret/steps/recommender.py`) rather than as a
server-side service, even though the input (profile) is currently only
computed server-side. Rationale is in the design doc §2 — short
version: the profile dict is already plain JSON-safe Python, the
`PipelineSpec.steps_json` shape it targets is also just a
`list[dict]`, and keeping the rules next to the step catalog
(`STEP_REGISTRY`) they reference means one file to update if a step id
changes. The server route is a thin ~30-line adapter.

## Test results

- `uv run pytest packages/engine/tests/test_recommender.py -q` — **21
  passed**.
- `uv run pytest packages/engine/tests/ -q` (full engine regression,
  ~16 min) — **405 passed, 1 skipped, 1 pre-existing failure**
  unrelated to this change:
  `test_core_architecture.py::test_describe_setup_params_feeds_a_react_form`
  fails on a group-name capitalization mismatch ("Cross-Validation" vs.
  "Cross-validation") inside `pycaret/api/describe.py`
  (`_common_setup_params`) — code this sub-project never touches.
  Confirmed pre-existing by stashing every change made this session
  and re-running the same test in isolation: it fails identically.
  Left as-is — out of this sub-project's scope.
- `uv run pytest services/api/tests/test_recommendations_api.py -q` —
  **3 passed**.
- `uv run pytest services/api/tests/test_session26.py
  services/api/tests/test_pipeline_specs_api.py
  services/api/tests/test_pipeline_steps_catalog.py -q` (regression
  subset covering `data_sources.py` + Pipeline Studio) — **22 passed**
  (155.85s; pre-existing warnings from sklearn/roc_auc_score in
  `test_session26.py`, unrelated to this change).

## Lint

`uv run ruff check` and `uv run ruff format --check` — **clean** on
every file touched/created:
- `packages/engine/pycaret/steps/recommender.py`
- `packages/engine/tests/test_recommender.py`
- `services/api/pycaret_server/api/recommendations.py`
- `services/api/pycaret_server/api/schemas.py`
- `services/api/pycaret_server/app.py`
- `services/api/tests/test_recommendations_api.py`

## Commits (on `feature/recommendation-engine`)

1. `docs(recommendation-engine): design + implementation plan for sub-project C`
2. `feat(engine): deterministic rule-based recommendation engine`
3. `feat(server): expose recommendation engine via GET /data-sources/{id}/recommendations`

No merge/rebase onto `main`, nothing pushed.

## Out of scope / not done

- No new DB table — recommendations are computed on demand, not
  persisted (see design doc §6, matches the "no new mutation endpoint
  for 'accept'" call).
- No frontend changes (sub-project B's territory).
- `docs/revamp/` was not touched (explicit constraint).
- No `version =` or `LICENSE` changes.
- No new dependencies.

## Fix round 1

Addressed two independent code-review findings, both scoped to the
existing recommender files (no new files).

### 1. Target-column exclusion

`recommend_steps()` had no way to know which column was the
supervised label, so a near-normal numeric target could get
StandardScaler/imputation/PCA recommended on it, and a categorical
target could get One-Hot/Frequency-encoding recommended.

- `packages/engine/pycaret/steps/recommender.py`:
  - `recommend_steps(profile, target_column: str | None = None)` — new
    optional parameter, default `None` preserves prior behavior
    exactly.
  - When given, the matching column is tagged with an internal
    `_is_target` marker (via a shallow dict copy — the caller's
    profile is never mutated) before the rules run.
  - `_excluded()` now also returns `True` for `_is_target` columns, so
    the target is skipped by every rule that already routes through
    it: imputation, one-hot/frequency encoding, both scalers,
    correlation-based removal, and PCA.
  - `_drop_constant_columns()` / `_drop_id_like_columns()` don't call
    `_excluded()` (they define their own inclusion predicate), so each
    got an explicit `and not c.get("_is_target")` guard — the target is
    never recommended for removal even if it happens to look constant
    or ID-like.
- `services/api/pycaret_server/api/recommendations.py`: `GET
  /api/v1/data-sources/{data_source_id}/recommendations` gained an
  optional `target_column: str | None = None` query parameter,
  forwarded straight through to `recommend_steps(profile,
  target_column=target_column)`.
- Tests added in `packages/engine/tests/test_recommender.py`: target
  exclusion from the standard-scaler, encoding, imputation, PCA, and
  correlation-removal rules; target exclusion from the constant/ID-like
  drop rules; an unknown-target-name no-op case; and a
  backward-compatibility check that omitting `target_column` still
  triggers the same recommendation as before.
- Test added in `services/api/tests/test_recommendations_api.py`:
  hits the live endpoint with and without `?target_column=color`,
  confirming the encoding recommendation for that column disappears
  only when it's named as the target, and unrelated recommendations
  are unaffected.

### 2. Threshold boundary tests

Added dedicated boundary tests pinning every documented cutoff
constant in `recommender.py`, both sides of each edge, in
`packages/engine/tests/test_recommender.py`:

- `LOW_CARDINALITY_MAX_UNIQUE` (10, inclusive) /
  `HIGH_CARDINALITY_MIN_UNIQUE` (20, exclusive) —
  `test_cardinality_threshold_boundaries` covers `unique` = 10, 11, 20,
  21, including the deliberate no-recommendation gap between them.
- `NORMAL_SKEW_MAX` (0.5, inclusive, both signs) —
  `test_normality_skew_threshold_boundaries` covers skew = 0.5, 0.51,
  -0.5, -0.51 with kurtosis held at 0.
- `NORMAL_KURTOSIS_MAX` (1.0, inclusive, both signs) —
  `test_normality_kurtosis_threshold_boundaries` covers kurtosis = 1.0,
  1.01, -1.0, -1.01 with skew held at 0.
- `MANY_OUTLIERS_PCT` (0.05, exclusive) —
  `test_outliers_pct_threshold_boundaries` covers outliers = 5% (falls
  through to the normality check → StandardScaler) and 6% (→
  RobustScaler) of 100 rows.
- `HIGH_CORRELATION_THRESHOLD` (0.95, exclusive) —
  `test_correlation_threshold_boundaries` covers r = 0.95 (excluded)
  and r = 0.96 (included) in the same correlation matrix.
- `MANY_VARIABLES_THRESHOLD` (100, inclusive) —
  `test_many_variables_pca_threshold_boundary` covers 99 columns (no
  PCA) and 100 columns (PCA recommended).

### Test results

`uv run pytest packages/engine/tests/test_recommender.py
services/api/tests/test_recommendations_api.py -v` — **38 passed**
(34 engine + 4 API), 111.29s. No regressions in the existing 21 engine
/ 4 API tests (one new API test added: `test_recommendations_endpoint_
excludes_target_column`; the other three server tests are unchanged
from the original implementation).

### Lint

`uv run ruff check` and `uv run ruff format --check` — clean on all
four touched files:
`packages/engine/pycaret/steps/recommender.py`,
`packages/engine/tests/test_recommender.py`,
`services/api/pycaret_server/api/recommendations.py`,
`services/api/tests/test_recommendations_api.py`.

### Commits

- `fix(engine): exclude target column from recommendation rules`
- `test(engine): pin recommender threshold boundaries`

No merge/rebase onto `main`, nothing pushed.
