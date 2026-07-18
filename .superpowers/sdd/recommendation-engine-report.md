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
