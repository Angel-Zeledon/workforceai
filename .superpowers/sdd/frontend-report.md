# Pipeline Studio — frontend (Sub-project B) — final report

Worktree: `C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\pipeline-studio-frontend`
Branch: `feature/pipeline-studio-frontend` (branched from `main` @ `4d753421`)
Status: **complete** — all planned chunks implemented, tests/typecheck/lint/build green.

## What was built

A visual, drag-and-drop editor for `PipelineSpec` (sub-project A's engine
step catalog + versioned CRUD API), matching the brief in
`docs/superpowers/plans/2026-07-18-pipeline-studio-frontend.md`:

- **Step catalog browser** (`StepCatalogPanel`) — groups `GET
  /pipeline-steps/catalog` by category, with search, drag-source, and a
  "+ Add" click-to-add fallback.
- **Canvas** (`PipelineStudioCanvas` + `PipelineStepBlock`) — the linear
  Dataset → [step block]* → Model selection → Result chain. Native
  HTML5 drag-and-drop for both reordering existing blocks and dropping
  new ones from the catalog. Each block shows icon/name/description, a
  param+column summary, per-block validation state, and
  duplicate/delete/enable-toggle controls.
- **Step config panel** (`StepConfigPanel` + `StepParamInput`) — a
  dynamic param form generated from `StepCard.param_schema` (same
  kind-dispatch pattern as `DynamicForm.tsx`'s `ParamInput`, extended
  with `columns`/`model_id`/`metric_id`/`list`/`unknown` kinds) plus a
  column-scope checklist hinted (not hard-blocked) by
  `applicable_dtypes`.
- **Model selection panel** (`ModelSelectionPanel`) — single algorithm
  vs. "compare N", reusing the existing `describe/models` +
  `describe/metrics` introspection (same source `NewExperiment.tsx`
  uses).
- **Editor page** (`pages/PipelineStudio.tsx`) — wires everything
  together with Save (versioned PATCH) / Validate (`/validate`,
  per-block errors + remaining-column count) / Execute (`/execute` →
  navigates to the existing `/runs/:runId` page for polling/leaderboard/
  event-log, reusing that machinery rather than re-implementing it). A
  version switcher and a "Runs from this pipeline" list live on the same
  page.
- **List page** (`pages/PipelineStudioList.tsx`) — project-scoped list
  of `PipelineSpec` families (latest version each) + a "New pipeline"
  dialog (name/task/data source/target) that snapshots a `Dataset` for
  the chosen `DataSource` if one doesn't exist yet, then creates the
  spec.
- Routes added to `App.tsx`:
  `/workspaces/:wsId/projects/:projectId/pipeline-studio` (list) and
  `/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId`
  (editor). Linked from `ProjectDetail.tsx`'s header.

## Key decisions (full reasoning in the design doc)

Design doc: `docs/superpowers/specs/2026-07-18-pipeline-studio-frontend-design.md`
Plan: `docs/superpowers/plans/2026-07-18-pipeline-studio-frontend.md`

1. **No new drag-and-drop dependency.** `PipelineSpec.steps` is a
   linear array, not a graph — `@xyflow/react`'s core value (free 2D
   node placement, arbitrary edges, pan/zoom) doesn't apply. Built the
   canvas as a hand-rolled vertical list using the native HTML5 DnD API
   instead, visually extending `PipelineDiagram.tsx`'s existing
   vocabulary. Also sidesteps `AGENTS.md`'s requirement to log new deps
   in `docs/revamp/DECISIONS.md`, a directory this session can't touch.
   **Zero new npm dependencies were added** — `package.json` is
   untouched.
2. **Client-side `dataset_id → DataSource.id` resolution.**
   `PipelineSpecResponse` only carries `dataset_id` (a `Dataset`
   snapshot FK); the editor needs the raw `DataSource.id` to profile
   columns and to execute. No backend endpoint resolves this, and
   adding one is out of scope (backend belongs to sub-project A).
   Resolved via `apps/web/src/api/pipelineDatasetResolver.ts`: a
   `localStorage` cache written at spec-creation time, with a
   workspace-wide scan fallback for specs opened without a cached
   mapping (e.g. after a storage clear). Flagged as a backend follow-up
   (add `data_source_id` to `PipelineSpecResponse`) in the design doc.
3. **Honest per-block execution status.** The engine doesn't emit
   per-transform-step events, only per-`Trial` (i.e. per-model). Blocks
   show real validation state from `/validate`; the model-selection
   block is where genuine per-trial status/duration would show up (not
   yet wired to live polling — see "What's left" below).
4. **No client-side schema-evolution simulation.** Column pickers show
   the dataset's full original column list; `remaining_columns` from
   the last `/validate` call is surfaced as an informational summary
   instead of trying to re-derive it in the browser.
5. **Validate/Execute always act on a persisted version.** Both first
   call the same PATCH that the Save button uses if there are unsaved
   local edits (there is no way to validate/execute an in-memory
   draft against the server), then proceed with the resulting id.

## What's tested

60 new tests across 9 new test files (all passing, part of the full
suite's 115 tests / 26 files), following the
codebase's existing Vitest + Testing Library conventions
(`vi.mock('@/api/endpoints', ...)`, `QueryClientProvider` +
`MemoryRouter` wrap helpers, matching `DynamicForm.test.tsx` /
`ExperimentDesignerModal.test.tsx` / `WorkspaceMembers.test.tsx`):

- `PipelineStudio.helpers.test.ts` — pure array ops (add/remove/
  duplicate/reorder/toggle/update).
- `StepParamInput.test.tsx` — every kind's widget dispatch.
- `StepCatalogPanel.test.tsx` — grouping, search, add-callback.
- `PipelineStudioCanvas.test.tsx` — render order, select/duplicate/
  delete/toggle callbacks, drag-and-drop (both "new step from catalog"
  and "reorder existing block") via the documented RTL fake-`DataTransfer`
  pattern, empty-state drop zone.
- `StepConfigPanel.test.tsx` — param rendering/defaults, column
  checkboxes, dtype-mismatch flagging, "select all matching".
- `ModelSelectionPanel.test.tsx` — single/compare mode switch, model/
  metric selection.
- `pipelineDatasetResolver.test.ts` — cache round-trip, scan fallback,
  not-found case.
- `PipelineStudioList.test.tsx` — empty state, list rendering with
  joined task, full create-dialog flow (dataset snapshot ensure →
  create → navigate).
- `PipelineStudio.test.tsx` — render, add-step-then-Save-and-navigate,
  Validate-saves-first-then-calls-/validate, Execute-requires-a-model-
  then-saves-and-dispatches-and-navigates.

**Not tested / known gaps:**
- No end-to-end test of native drag events originating from
  `StepCatalogPanel` onto the canvas (jsdom has no real DnD; the canvas
  test covers the drop-handling logic directly via a fake
  `DataTransfer`, which is the standard RTL pattern for this).
- The version-switcher `<select>` and the "Runs from this pipeline"
  list aren't covered by a dedicated test (both are thin, low-risk
  read-only renders).
- No test exercises `ModelSelectionPanel`'s `n_select`/sort-metric
  inputs in isolation from the rest of the flow (covered indirectly by
  the panel's own render, not by a dedicated interaction test).

## What's left / possible follow-ups

- Live per-`Trial` status/duration polling on the model-selection block
  while a Run dispatched from the current version is in flight (data
  exists via `GET /runs/:id/trials`; just not wired into this page yet).
- Backend follow-up: add `data_source_id` directly to
  `PipelineSpecResponse` so `pipelineDatasetResolver.ts` can be deleted.
- If a future iteration needs genuine branching in the visual editor
  (not just at fit time), revisit `@xyflow/react` per design doc §6.

## How to run / preview

```bash
# Terminal 1 — backend (already has sub-project A's routes on main)
uv run --package pycaret-server pycaret-server serve --reload   # :8020

# Terminal 2 — frontend
cd apps/web && npm run dev                                       # :3020
```

Navigate to a project (`/workspaces/:wsId/projects/:projectId`) and
click **Pipeline Studio** in the header, or go directly to
`/workspaces/:wsId/projects/:projectId/pipeline-studio`.

Verification commands (all green as of this report):

```bash
cd apps/web
npm run typecheck   # tsc -b --noEmit — clean
npm run lint        # eslint --max-warnings 0 — clean
npm test            # vitest run — 26 files / 115 tests passing total
                     # (9 of those files / 60 of those tests are new)
npm run build       # tsc -b && vite build — succeeds (single-bundle size
                     # warning is pre-existing, unrelated to this change)
```

## New files

```
apps/web/src/api/pipelineDatasetResolver.ts(.test.ts)
apps/web/src/components/PipelineStudio.helpers.ts(.test.ts)
apps/web/src/components/StepParamInput.tsx(.test.tsx)
apps/web/src/components/stepCategoryStyle.tsx
apps/web/src/components/StepCatalogPanel.tsx(.test.tsx)
apps/web/src/components/PipelineStepBlock.tsx
apps/web/src/components/PipelineStudioCanvas.tsx(.test.tsx)
apps/web/src/components/StepConfigPanel.tsx(.test.tsx)
apps/web/src/components/ModelSelectionPanel.tsx(.test.tsx)
apps/web/src/pages/PipelineStudioList.tsx(.test.tsx)
apps/web/src/pages/PipelineStudio.tsx(.test.tsx)
docs/superpowers/specs/2026-07-18-pipeline-studio-frontend-design.md
docs/superpowers/plans/2026-07-18-pipeline-studio-frontend.md
```

## Modified files

```
apps/web/src/api/types.ts       — Pipeline Studio types (additive)
apps/web/src/api/endpoints.ts   — pipelineStepsApi, pipelineSpecsApi (additive)
apps/web/src/App.tsx             — two new routes
apps/web/src/pages/ProjectDetail.tsx — "Pipeline Studio" header link
```

No existing type, endpoint, component, or page was changed in a
backward-incompatible way. No new npm dependencies. No files under
`docs/revamp/` were touched. No backend files were touched.

## Commits on this branch (newest last)

```
aa211b15 Add Pipeline Studio design doc, plan, and API types/endpoints
32912131 Add StepParamInput widget and pure PipelineSpec.steps array helpers
c4f57200 Add Pipeline Studio catalog panel, step block, and canvas components
aba94153 Add StepConfigPanel: param form + column-scope picker for a block
180caad0 Add ModelSelectionPanel: single-vs-compare model picker
ce6335a5 Add dataset-to-data-source resolver for Pipeline Studio
d6f6cf5b Add PipelineStudioList page: project-scoped pipeline list + create dialog
b47e12fb Add PipelineStudio editor page: canvas + panels + save/validate/execute
275d91de Wire Pipeline Studio routes into App.tsx and link it from ProjectDetail
```

Not merged/rebased onto `main`, not pushed anywhere, per instructions.

## Fix round 1

Two findings from an independent code review, fixed on this branch:

1. **Execute-path failure modes were under-tested.**
   `PipelineStudio.tsx` already rendered `save.error` / `validateAction.error`
   / `executeAction.error` banners, but `PipelineStudio.test.tsx` only had
   happy-path coverage — nothing exercised `updateSpecMock` / `validateSpecMock`
   / `executeSpecMock` rejecting. Separately, `resolveDataSourceForDataset()`
   (in `pipelineDatasetResolver.ts`) — the fragile localStorage-cache-miss +
   workspace-scan fallback most likely to fail in real usage (cross-device,
   cleared cache, deleted data source) — had **no user-visible error at all**
   on failure: the dataset node just quietly rendered "No dataset selected"
   with no explanation.

   Fix: added an error banner in `PipelineStudio.tsx`'s header for both
   failure modes of the `dataSourceIdQuery` (the query wrapping the
   resolver) — a rejected promise, and a resolved `null` (no `DataSource`
   in the workspace owns the dataset). Added five new tests to
   `PipelineStudio.test.tsx`: Save/Validate/Execute each rejecting and
   rendering its error text, the resolver rejecting, and the resolver
   resolving to `null`.

2. **No keyboard-accessible way to reorder pipeline blocks.**
   `PipelineStepBlock.tsx` only supported reordering via native HTML5
   `draggable` drag-and-drop — no keyboard equivalent existed, so a
   keyboard-only user could add/configure/duplicate/delete/disable a step
   but never reorder one.

   Fix: added "Move up" / "Move down" icon buttons to `PipelineStepBlock`
   (disabled at the first/last position), wired in `PipelineStudioCanvas.tsx`
   to call the *same* `onReorder(fromIndex, toIndex)` callback the drag
   handlers already use — which in turn calls the existing `moveStep()`
   helper in `PipelineStudio.helpers.ts`. No new reorder algorithm was
   written; this is a second input path into the one that already existed.
   Added a test in `PipelineStudioCanvas.test.tsx` exercising click-driven
   (keyboard-operable, since these are real `<button>` elements) reorder
   in both directions, including the disabled-at-the-edges behavior.

### Verification (all green)

```
cd apps/web
npm run typecheck   # tsc -b --noEmit — clean
npm run lint        # eslint --max-warnings 0 — clean
npm test            # vitest run — 26 files / 121 tests passing (6 new)
npm run build       # tsc -b && vite build — succeeds in ~4m; same
                     # pre-existing single-bundle-size warning, unrelated
```

### Commits

```
a11fd77d Test execute-path failures and surface dataset-resolver error to the user
a80d75fa Add keyboard-accessible Move up/down controls to PipelineStepBlock
```

Not merged/rebased onto `main`, not pushed anywhere.
