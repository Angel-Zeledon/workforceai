# Pipeline Studio frontend — implementation plan

Companion to `docs/superpowers/specs/2026-07-18-pipeline-studio-frontend-design.md`.
Self-implementing plan (no handoff) — chunks are ordered so each one
leaves `npm run typecheck && npm run lint && npm test && npm run build`
green before moving to the next.

## Chunk 1 — Types + endpoints (no UI yet)

- Add `StepParamKind`, `StepParameterCard`, `StepCard`,
  `PipelineSpecStep`, `ModelSelection`, `PipelineSpecRead`,
  `PipelineSpecValidateResponse`, `PipelineSpecValidationError` to
  `api/types.ts`.
- Add `pipelineStepsApi` + `pipelineSpecsApi` to `api/endpoints.ts`.
- No tests needed (pure types + thin API wrappers, same as every other
  `*Api` object in the file) — verified by typecheck.

## Chunk 2 — `StepParamInput` (dynamic widget dispatch)

- New `components/StepParamInput.tsx`: kind-dispatch widget mirroring
  `DynamicForm.tsx`'s `ParamInput`, covering the full `StepParamKind`
  vocabulary (`bool, int, float, string, enum, list, column, columns,
  model_id, metric_id, unknown`). Reuses the same visual primitives
  (`.input`, switch, select) as `DynamicForm`.
- `StepParamInput.test.tsx`: one case per kind, mirroring
  `DynamicForm.test.tsx`'s structure.

## Chunk 3 — pure block-array helpers

- New `components/PipelineStudio.helpers.ts`: pure functions over
  `PipelineSpecStep[]` — `addStep`, `removeStep`, `duplicateStep`,
  `moveStep(fromIndex, toIndex)`, `toggleEnabled`, `seedParamsFromCatalog`.
  Kept pure + dependency-free so they're trivial to unit test and so
  `PipelineStudioCanvas` stays a thin presentational layer.
- `PipelineStudio.helpers.test.ts`: full coverage of the above.

## Chunk 4 — `StepCatalogPanel`

- New `components/StepCatalogPanel.tsx`: groups a `StepCard[]` by
  `category` (data-driven — no hardcoded category list), search box,
  each entry draggable (`draggable`, sets `dataTransfer` with the step
  id) and has a click-to-add button.
- `StepCatalogPanel.test.tsx`: groups render, search filters, "+ Add"
  fires the callback with the right step id.

## Chunk 5 — `PipelineStepBlock` + `PipelineStudioCanvas`

- New `components/PipelineStepBlock.tsx`: one block card — icon
  (category-derived), name, description, param/column-count summary,
  validation error banner (if present), enabled/disabled visual state,
  duplicate/delete/select affordances, drag handle.
- New `components/PipelineStudioCanvas.tsx`: renders Dataset node →
  ordered `PipelineStepBlock`s (native-DnD reorder + catalog drop
  target) → model-selection node → result node. Pure props in, callback
  events out (no data fetching).
- `PipelineStudioCanvas.test.tsx`: renders the chain in order, select
  callback fires on block click, delete/duplicate/toggle fire the right
  callback with the right step id, dropping a catalog step id at a given
  index calls `onAddStep`.

## Chunk 6 — `StepConfigPanel`

- New `components/StepConfigPanel.tsx`: param form for the selected
  block (via `StepParamInput`, grouped by `ParameterCard.group` like
  `DynamicForm`) + column-scope checkboxes (dataset columns, dimmed/
  flagged when they don't match `applicable_dtypes`, "select all
  matching" shortcut).
- `StepConfigPanel.test.tsx`: renders params for the right step,
  column checkboxes toggle scope, dtype-mismatch columns are visually
  flagged but still selectable.

## Chunk 7 — `ModelSelectionPanel`

- New `components/ModelSelectionPanel.tsx`: single ⇄ compare mode
  toggle; single = one model_id dropdown (from `describe/models`);
  compare = multi-select model ids + `n_select` stepper + sort-metric
  dropdown (from `describe/metrics`).
- `ModelSelectionPanel.test.tsx`: mode toggle swaps the two layouts,
  picking models/metrics fires `onChange` with the right
  `ModelSelection` shape.

## Chunk 8 — `pages/PipelineStudioList.tsx`

- Lists `PipelineSpec` families for a project (joins in `task` from
  each spec's backing `Experiment` since `PipelineSpecResponse` doesn't
  carry it). "New pipeline" dialog: name, task, data source, optional
  target column → ensures a `Dataset` snapshot exists
  (`datasetsApi.list`/`refresh`) → `pipelineSpecsApi.create` → remembers
  the dataset→data-source mapping in `localStorage` → navigates to the
  editor.
- `PipelineStudioList.test.tsx`: renders the list, create dialog wiring
  (mocked endpoints).

## Chunk 9 — `pages/PipelineStudio.tsx` (the editor)

- Loads: spec, its backing experiment (task/target), resolved
  data-source id (localStorage fast path + scan fallback), dataset
  profile (columns), step catalog, model + metric catalog for the
  task, run history for the family's experiment.
- Wires `PipelineStudioCanvas` + `StepCatalogPanel` +
  `StepConfigPanel`/`ModelSelectionPanel` together with local edit
  state (`steps`, `modelSelection`, `selectedBlockId`).
- Actions: Save (POST for a brand-new family / PATCH to version an
  existing one), Validate (surfaces per-block errors + remaining-column
  count), Execute (dispatches a Run, navigates to `/runs/:runId`).
- `PipelineStudio.test.tsx`: happy-path render with mocked endpoints;
  save/validate/execute call the right endpoint with the right body.

## Chunk 10 — routing + entry points

- Add both routes to `App.tsx`.
- Add a "Pipeline Studio" link on `ProjectDetail.tsx`'s header.

## Chunk 11 — full verification + report

- `npm run typecheck && npm run lint && npm test && npm run build` —
  must be green.
- Write `.superpowers/sdd/frontend-report.md`.
- Commit incrementally per chunk (already done along the way) — final
  check `git status` is clean.
