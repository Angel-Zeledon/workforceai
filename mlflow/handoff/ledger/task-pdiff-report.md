# task-pdiff report: git-like versioning of pipelines

Branch feat/studio-v2-pdiff (worktree sv2-pdiff). Design note: design-pdiff.md.

## Built
- Migration b4e8a2c6d9f1 (on a7d3c9e1b5f2, single head, reversible): pipeline_specs.label, restored_from_version, forked_from_spec_id (FK, SET NULL), forked_from_version.
- Diff engine `pycaret_server/pipeline_diff.py` (pure): steps added/removed/changed (columns, per parameter, on/off), reorder, recipe variants (nested step diff, renames), algorithms (added/removed, mode, manual params, tuning, recipe choice, n_select/sort), validation and forecast settings, dataset, target, name. Recipes skipped for time series. Caps: 200 items/list, 60 params, 300-char values; true counts kept in `summary`, `truncated` flag.
- API: `GET /pipeline-specs/{a}/diff/{b}` (viewer; same family only, 422 pipeline_versions_different_family; other project 404; soft-deleted versions allowed), results block with stored best metric per version, delta, direction-aware `improved`, run ids; `POST /pipeline-specs/{id}/restore` (editor, 409 pipeline_version_is_latest); PATCH accepts `label`; existing clone endpoint now records fork origin from any version; responses carry label, restored_from_version, forked_from {spec_id, version, name, deleted}. Error strings en+es.
- Web: "Compare versions" dialog (default selected vs previous, any pair, green/red/amber lines, plain step names via useOpText, algorithm names from the catalogue, results strip with run links and delta, "no run" messages), version messages in the selector, optional "what did you change" field on save, "Duplicate as a new pipeline" (existing DuplicateDialog) and "Restore this version" (confirm dialog) in the overflow and the dialog, "Forked from X vN" link and "Restored from vN". en+es strings, HelpTip.

## Verification (VPS)
- pytest: test_pipeline_diff.py 18 passed; test_pipeline_versions_api.py 21 passed; test_error_codes.py 7 passed; test_pipeline_specs_api.py 12 passed.
- web (final commit bc3df634): tsc 0, eslint 0, vitest ALL 194 files, 1754 tests passed.

## Not done / not verified
- The error path of the compare dialog (failed request) has no test: a test for it failed on the VPS with an unexplained "boom" and I removed it rather than ship it unexplained.
- No rate limit on the diff endpoint (two row reads plus up to 100 run rows).
- Results only count runs ranked by the same metric; a version whose runs were ranked by another metric shows "no scored run" instead of a converted number.
- Not visually checked in a browser (375 px, dark mode).

## Decisions for the owner
- Restore marker and fork origin are columns, not text in `label`, so the UI says "Restored from v3" in the reader's language.
- Fork origin is copied to every later version of the forked pipeline.
- Target column cannot differ within a family (shared experiment); it is still compared.
