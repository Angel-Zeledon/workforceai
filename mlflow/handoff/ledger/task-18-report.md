# Task 18 report: pipeline management (duplicate, delete, templates)

Branch feat/studio-v2-t18 (worktree sv2-t18), base 1f4c8865.

## Backend
- Migration `7d3e91c4b5a2` (down_revision `a8b9c0d1e2f3`, the head in base): adds nullable `pipeline_specs.deleted_at` and new table `pipeline_templates` (workspace-scoped: name, description, task, steps_json, model_selection_json). Controller must re-chain.
- `POST /pipeline-specs/{id}/clone` {name?, dataset_id?, target_column?}: new family v1 with its own backing Experiment (unique name auto-suffixed). Retargeting onto another dataset (same workspace) re-validates steps via `simulate_schema` (names plus unambiguous dtypes) and the target column; 422 on missing column, 404 on foreign dataset. Model selection re-validated with `validate_model_selection`.
- `DELETE /pipeline-specs/{id}`: soft-deletes the whole family. List, PATCH, execute, clone, save-as-template return 404 for deleted specs; GET by id and family versions stay readable so existing run links keep working. Runs keep snapshots (untouched).
- `api/pipeline_templates.py` (separate from ExperimentTemplate): `GET/POST /workspaces/{ws}/pipeline-templates`, `POST /pipeline-specs/{id}/save-as-template`, `DELETE /pipeline-templates/{id}`, `POST /pipeline-templates/{id}/create-pipeline` {project_id, name, dataset_id?, target_column?, task?}. Task override re-validates the model selection against the catalogue for that task.
- Shared helper `create_spec_family` in pipeline_specs.py.

## Web
- `components/PipelineManagement.tsx`: Duplicate, Save-as-template, Delete dialogs, TemplatesGallery with Use-template dialog; uses Button/Card/Select primitives and lucide icons.
- `PipelineStudioList.tsx`: Card list with per-row ghost icon buttons (duplicate, template, delete) and the gallery. Endpoints/types added (`pipelineSpecsApi.clone/remove/saveAsTemplate`, `pipelineTemplatesApi`).

## Tests
- services/api/tests/test_pipeline_management.py (clone, delete, template roundtrip and column validation) plus the existing pipeline-spec suites.
- PipelineStudioList.test.tsx: 6 tests pass.

## Release-notes entry (for controller)
ADDED: Pipeline management in Pipeline Studio: duplicate a pipeline (optionally onto another dataset with column re-validation), soft-delete a pipeline family, and workspace pipeline templates (save from a pipeline, create from a template), with buttons and a templates gallery on the pipelines list. CHANGED: alembic 7d3e91c4b5a2 adds `pipeline_specs.deleted_at` and `pipeline_templates`.

## Concerns
- Templates with column-specific steps cannot be bound to a dataset lacking those columns (strict 422); users can create unbound and edit.
- Use-template target column is a free-text input (no profile lookup).

## Fix round 1

Changes
- Clone: an explicit `target_column` is now validated whenever supplied (also on the same dataset); `validate_steps_on_dataset(check_steps=...)` split target vs step checks. Test rewritten to expect 422.
- `create_pipeline_spec`: backing experiment name now via `_unique_experiment_name`, so a soft-deleted pipeline's name no longer causes an IntegrityError (500). A live pipeline with the same name returns a clean 409. Tested both.
- Template delete: in-app confirm dialog, surfaces the API error, Button primitive.
- Minors: dialog state/error reset on open; optional target column in Duplicate; gallery empty-state hint ("Save as template"); create-from-template requires target_column for classification/regression when dataset_id given (422, and the UI disables submit); template task validated (supported tasks only, 400) and max_length on name (128) / description (2000) in template, from-spec, clone and from-template payloads; PipelineStudioList.tsx and its test re-based on the original file and formatted with single quotes / width 100 (diff is now only real changes); header and empty-state buttons, dialog footers and selects use Button/Select primitives, raw svg icons replaced by lucide (Plus, Workflow). Plain text inputs keep the global `input`/`field` classes because there is no Input primitive.
- Tests added (server): cross-workspace dataset on clone (404), second valid dataset retarget, retarget with missing column (422), model_selection re-validation on clone, GET by id and versions still work after delete while patch/execute/clone/save-as-template 404, deleted-name reuse and live 409, foreign project / foreign workspace template use (404), template payload validation. (web) duplicate onto another dataset with target, API error display plus dialog reset, row disappears after delete, use-template, target required, gallery delete with confirm and error, gallery hint.

Verification (fix round 1)
- `uv run --package pycaret-server pytest` on test_pipeline_management.py + test_pipeline_specs_{api,execute,model,models}.py: 53 passed.
- `uv run ruff check` + `ruff format --check` on touched Python: all checks passed, 4 files formatted.
- `cd apps/web && npm run typecheck && npm run lint && npm test && npm run build`: typecheck/lint clean, 27 files / 158 tests passed, build ok (exit 0).
