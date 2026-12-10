# Task P8 report: persisted recommendation dismissals

Status: **DONE**. Worktree `.worktrees/sv2-p8`, branch `feat/studio-v2-p8`, base `9530a970`. Not pushed, not merged. `orchestrator.py` not touched.

## Commits

- `510f9095` feat(api): persist recommendation dismissals per user and spec family
- `05021606` feat(web): Studio recommendation dismissals persist through the API (+ release-notes line)

## Scope choice

Recommendations are keyed on the data source (plus target), and dismissals on the engine `rule` (step ids are re-minted per call). Data sources are workspace-scoped, so they cannot use the T27 project-role helpers on their own. The Studio panel always lives inside a pipeline spec, so the scope is **user + spec family + the family's data source + rule**:

- The family keeps dismissals across saved versions (save navigates to a new spec id).
- The data source is derived server-side (`spec.dataset_id -> Dataset.data_source_id`), never sent by the client. Pointing the family at another dataset brings its recommendations back.

## API

- Table `recommendation_dismissals`: `user_id` (FK users, CASCADE), `experiment_id` (FK experiments, CASCADE), `spec_family_id`, `data_source_id` (FK data_sources, CASCADE), `rule` (String 64). Unique constraint `uq_recommendation_dismissal(user_id, spec_family_id, data_source_id, rule)`.
- Migration **`492abec9d229`**, `down_revision = 5b8e2f4a9c13`. It is the single head, and a test asserts it.
- Routes, in `api/recommendations.py` (router already mounted):
  - `GET /pipeline-specs/{id}/recommendation-dismissals` returns `{spec_family_id, data_source_id, rules}`. It reads soft-deleted versions too, like `GET /pipeline-specs/{id}`.
  - `POST` with `{rule}` is idempotent; a concurrent duplicate is handled through `IntegrityError` and rollback. It returns 409 when the spec has no dataset.
  - `DELETE` with `?rule=` restores that one rule; without it, the route restores all of them.
  - Rule pattern: `^[a-z0-9_]{1,64}$`. Anything else returns 422.
- Access: `require_spec_role(..., "viewer")`. A dismissal is the caller's own view preference, not a project change, so viewers can dismiss too. Outsiders and private projects get 404.
- Cleanup:
  - An ORM cascade on `Experiment.recommendation_dismissals` covers experiment and project deletes on SQLite.
  - Account deletion (`auth.delete_me`) drops the user's rows. The user row is kept there, so the FK cascade would not fire.

## Web

- `RecommendationsPanel` has a new required `pipelineSpecId` prop; `PipelineStudio` passes `spec.data.id`.
- Dismissals load through `pipelineSpecsApi.recommendationDismissals`.
- Dismiss and "Show dismissed" are optimistic mutations. They roll back on error and show `recommendations.dismissError` (en + es).
- If the dismissals fail to load, nothing is hidden.
- New types and endpoints: `RecommendationDismissals`, `recommendationDismissals`, `dismissRecommendation` and `restoreRecommendations`.

## Tests

- **API**: `test_recommendation_dismissals.py`, **10 passed**. It covers:
  - dismiss, list and restore (one rule and all rules), and idempotency
  - per-user isolation
  - the role matrix (all 6 readers can dismiss, the outsider gets 404, a missing spec gets 404)
  - a private project (`PYCARET_PROJECT_DEFAULT_ROLE=none`)
  - rule validation
  - a new version keeps dismissals, and a new dataset resets them
  - a spec with no dataset returns 409
  - experiment delete and account delete cascades
  - migration single head, upgrade and downgrade round trip
- **Regression**: `test_recommendations_api.py` + `test_account.py`, **32 passed**.
- **Web**:
  - `npm run typecheck` and `npm run lint` are clean.
  - Vitest: RecommendationsPanel 14 + endpoints.recommendations 7, PipelineStudio + components/runs.i18n 41, pages/studio.i18n 13 and i18n 25. All passed.
- Ruff check and format are clean on the touched Python files.

## Release note (appended under Changed)

`CHANGED`: dismissed Pipeline Studio recommendations stay dismissed, saved per user, pipeline family and dataset (migration `492abec9d229`).

## Concerns

1. Other polish packages run in parallel. If any of them adds a migration, they will all chain off `5b8e2f4a9c13` and one must be re-parented at merge. The single-head test in `test_recommendation_dismissals.py` hard-codes `492abec9d229` as the head and will flag that case.
2. The Studio has no viewer gating of the panel (P1 owns viewer UX). Viewers can dismiss, which is intended.
3. No browser check of the error line at 375px or in dark mode. It reuses the existing `.error` class.
4. A fresh `uv` venv and `npm ci` were created in this worktree.
