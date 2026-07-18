# Implementation plan — Deterministic Recommendation Engine (Sub-project C)

Design doc: `docs/superpowers/specs/2026-07-18-recommendation-engine-design.md`

## Steps

1. **Engine: `packages/engine/pycaret/steps/recommender.py`**
   - Module-level threshold constants (§3 of design doc).
   - Small internal helpers: `_is_excluded(column) -> bool` (constant or
     id-like), `_high_correlation_columns(correlations) -> list[str]`.
   - `recommend_steps(profile: dict) -> list[dict]` — the public entry
     point, pure function, `from __future__ import annotations`, full
     type hints, no I/O.
   - Each rule implemented as a small private function returning
     `dict | None` (or a list for multi-step rules), assembled in
     pipeline order inside `recommend_steps`.
   - Step `id` fields generated via `uuid.uuid4()` (matches how
     `PipelineSpec.family_id` and other engine-adjacent ids are minted
     elsewhere in the repo).

2. **Engine tests: `packages/engine/tests/test_recommender.py`**
   - TDD: write fixtures + assertions first rule-by-rule, watch them
     fail against a stub, then implement.
   - One fixture builder helper (`_col(...)`) to keep each test's
     profile dict short and readable.
   - A test per rule (10 rules + the bonus) + one combined scenario
     test that exercises pipeline ordering (drops before impute before
     encode before scale before PCA).
   - Edge cases: empty `correlations` (None, or <2 numeric cols), a
     dataset with zero categorical columns, a numeric column with
     `stats: None` (all-missing column — shouldn't crash), a column
     that is simultaneously constant AND would otherwise match another
     rule (must appear only in the drop-constant step).

3. **Server: `services/api/pycaret_server/api/recommendations.py`**
   - New `APIRouter(tags=["recommendations"])`.
   - `GET /data-sources/{data_source_id}/recommendations` — mirrors
     `data_sources.dataset_profile`'s auth/lookup, then delegates to it
     for the profile and to `pycaret.steps.recommender.recommend_steps`
     for the rules.
   - Add `PipelineRecommendationResponse` / item schema to
     `services/api/pycaret_server/api/schemas.py` (or return a plain
     dict, matching `pipeline_steps.py`'s precedent of returning
     `list[dict]` without a Pydantic response model where the shape is
     already engine-owned) — decide based on whether a typed
     `response_model` adds value here; lean toward a light Pydantic
     wrapper for the top-level envelope (`data_source_id`,
     `recommendations`) since that part *is* server-owned, while each
     recommendation item stays a plain `dict` (mirrors
     `PipelineSpecResponse.steps: list[dict[str, Any]]`).

4. **Mount the router** in `services/api/pycaret_server/app.py`'s
   import list + `include_router` loop, next to `pipeline_specs` /
   `pipeline_steps`.

5. **Server test: `services/api/tests/test_recommendations_api.py`**
   - Reuse the `client` fixture pattern from `test_session26.py`
     (bootstrap, upload CSV via the real endpoint).
   - Craft a CSV with: one constant column, one ID-like column, one
     numeric column engineered to have >5% IQR outliers, one numeric
     column engineered to look normal, one low-cardinality categorical
     column, one high-cardinality categorical column.
   - Assert the response contains recommendations for each of those
     rule names, with the right columns and non-empty reasoning.
   - 404 test for an unknown data source id (mirrors
     `test_dataset_profile_404_for_unknown_id`).

6. **Lint + test loop**
   - `uv run ruff check <touched files>` / `uv run ruff format --check <touched files>`.
   - `uv run pytest packages/engine/tests/test_recommender.py -q`
   - `uv run pytest packages/engine/tests/ -q` (regression — nothing
     else in the engine should move).
   - `uv run pytest services/api/tests/test_recommendations_api.py -q`
   - `uv run pytest services/api/tests/ -q` (regression subset; skip if
     the full suite is too slow, but at minimum re-run
     `test_session26.py` since it also exercises `data_sources.py`).

7. **Commit incrementally**: design+plan docs in one commit, engine
   module + engine tests in a second, server route + server test +
   app.py mount in a third. Each commit passes lint + its own tests.

8. **Final report** to `.superpowers/sdd/recommendation-engine-report.md`.
