# design: endpoint and model names (task EPNAMES)

Problem: with per-algorithm recipes one run holds `lr` and `lr@auto`; both proposed the same name/slug and nothing said which model sat behind a route.

## What
- `pycaret_server/model_identity.py`: one place for (a) the `model` block, (b) name/slug suggestions, (c) availability stepping (`-2`, `-3`).
- Suggested name = project name + algorithm id + recipe tag when not base (`churn-lr`, `churn-lr-auto`, `churn-lr-robust`). Slug = pipeline name + same tag (not repeated if the name already ends with it).
- A promote name already held by the same algorithm+recipe is kept (adds a version); held by another algorithm/recipe it is stepped, so two models never become versions of one entry. Slugs are globally unique, stepped on any clash.

## API (additive only)
- `GET /runs/{run}/trials/{trial}/promote-suggestion` -> `{name, model}` (viewer).
- `GET /pipelines/{id}/deploy-suggestion`, `GET /registered-models/{m}/versions/{v}/deploy-suggestion` -> `{endpoint_slug, model}` (workspace member).
- `model` block: `{name, version, algorithm:{id,name}, recipe:{mode,variant_id,name}, trial_id, run_id}` on the predict response (slug and alias routes), `GET /deployments/{id}`, list, and `/deployments/{id}/endpoint`. Ids and display names only: no path, hash, params, metrics or dataset. Built defensively: any failure yields `null`, never a failed prediction. OpenAPI: `ModelInfo` on `PredictResponse`.
- No migration, no new error codes.

## UI
Deploy dialogs (pipeline, registry version) and the promote dialog seed from the suggestion (user edits stay); "Serves: Logistic Regression - Auto recipe - v2" line in the dialogs, deployment header (with trial link), deployments list, "use the endpoint" card; snippets get a model comment and print the `model` of the response. en+es.

## MCP
`register_model` preview returns `suggested_name`; `deploy_model` preview returns `suggested_slug` + `serves`; `predict` returns `model`.

## Open questions
- Non-members of a public route get the block without trial_id and run_id (owner ruling); members and keys of the workspace keep them.
