# design-pdiff: git-like versioning of pipelines

Branch feat/studio-v2-pdiff. Builds on PipelineSpec rows that share a family_id.

## Data model (migration b4e8a2c6d9f1, on top of a7d3c9e1b5f2, reversible)
pipeline_specs gets 4 nullable columns:
- label (140): optional commit-style message of a saved version.
- restored_from_version: set by "Restore this version" (UI renders "Restored from v3" in the user's language).
- forked_from_spec_id (FK pipeline_specs, SET NULL) + forked_from_version: origin of a duplicated pipeline, carried to every later version of the new family.

## API
- PATCH /pipeline-specs/{id}: new optional `label`.
- POST /pipeline-specs/{id}/clone (existing, reused): now records the fork origin (works from any version).
- POST /pipeline-specs/{id}/restore {label?} (editor): copies that version as the newest of the same family; 409 pipeline_version_is_latest if it is already the newest.
- GET /pipeline-specs/{a}/diff/{b} (viewer): same family only (422 pipeline_versions_different_family), another project = 404, soft-deleted versions allowed. Returns {a, b, task, diff, results}.
- PipelineSpecResponse gains label, restored_from_version, forked_from {spec_id, version, name, deleted}.

## Diff engine (pycaret_server/pipeline_diff.py, pure)
Steps matched by instance id, then by type (identical settings first, else the lone leftover). Reports added / removed / changed (enabled, columns added/removed, params), reordered. Recipe variants (added/removed/changed with nested step diff, renames). Models: added/removed/changed (mode, manual params, tuning, recipe choice) plus n_select/sort. validation / forecast settings, dataset, target, name. Time series: recipes are not diffed. Caps: 200 items per list, 60 params, values clipped to 300 chars; `summary` keeps true counts, `truncated` flags a cut. Ids only: the web renders plain step names (same useOpText as the Columns step).

## Results
Only stored numbers. Per version, finished runs (newest 50) with metrics_summary.best + ranked_by. Compared metric = ranked_by of the newest scored run of b (else a); only runs ranked by that metric count; best by direction. `a`/`b` null = no scored run (UI says so). delta = b - a, `improved` honours direction.

## UI
- Version selector options show "v3 - message". A "Compare versions" button opens a dialog (default: selected vs previous), pickers for any two versions, commit-style diff (green added / red removed / amber changed), results strip with run links, header with both messages.
- Save version: optional "what did you change?" input.
- Overflow menu: "Duplicate as a new pipeline" (existing DuplicateDialog, from the viewed version), "Restore this version" (when not the newest).
- "Forked from X v3" link and "Restored from v2" under the version selector.

## Limits / open questions
- No rate limit on diff (two row reads + 100 run rows).
- Target cannot differ inside a family (shared experiment); the field is still compared.
- Forking only copies within the same project (existing clone behaviour).
