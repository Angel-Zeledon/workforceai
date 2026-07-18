# Pipeline Studio — Visual Drag & Drop Editor (Sub-project B)

Status: draft, implemented incrementally in this session.
Depends on: Sub-project A (engine step catalog + `PipelineSpec` CRUD,
already on `main` as of `4d753421`).

This is a frontend-only sub-project. No backend files are touched.

## 1. Scope

Build the visual editor described in `PORPUSE.md` §3/§4 on top of the
already-shipped backend surface:

- Browse the step catalog (`GET /pipeline-steps/catalog`), grouped by
  category.
- Assemble a linear chain: Dataset → [transform block]* → Model
  selection → Result.
- Configure each block from its `param_schema` (dynamic form, same
  widget-per-`kind` principle as `ExperimentConfigForm.tsx` /
  `DynamicForm.tsx`) plus a column scope picker filtered/hinted by
  `applicable_dtypes`.
- Reorder / duplicate / delete / disable blocks.
- Model-selection block: single algorithm or "compare N", reusing the
  existing `describe/models` + `describe/metrics` introspection the
  same way `NewExperiment.tsx` does.
- Save (versioned PATCH/POST), Validate (`/validate`, per-block error
  surfacing), Execute (`/execute` → existing `Run`/`Trial` machinery).
- List/switch between multiple independent `PipelineSpec`s per
  project, and between versions of the same spec family.

## 2. Decisions

### 2.1 No new drag-and-drop / node-graph dependency

The obvious library choice — `@xyflow/react` (React Flow) — is built
for **arbitrary 2D graphs**: free node placement, pan/zoom, minimap,
edges between any two nodes. `PipelineSpec.steps` is not a graph, it's
an **ordered linear array** (`Dataset → step → step → … → Model →
Result`). None of React Flow's core value (free positioning, arbitrary
edges, viewport controls) applies here; adopting it would mean fighting
its canvas/viewport model to constrain it back into a vertical list,
for ~15KB+ gzip of a dependency whose actual API surface we'd barely
touch.

Two more concrete reasons tipped this decision:

- **Repo convention.** Every existing visual surface in `apps/web`
  (`PipelineDiagram.tsx`, `ExperimentConfigForm.tsx`) is hand-rolled
  Tailwind + inline SVG connectors — there is currently **zero**
  component-library dependency in this app. Reaching for a heavyweight
  graph-editing library for the one part of the app that is
  structurally a *list* would be the first crack in that convention.
- **`AGENTS.md` requires new deps to be logged in
  `docs/revamp/DECISIONS.md`**, which is under `docs/revamp/` — a
  directory this session is explicitly forbidden from touching without
  separate user approval. Since I can't complete that half of the
  normal process for a new dependency, avoiding the new dependency
  altogether removes the conflict rather than working around it.

**Decision:** implement the canvas as a hand-rolled vertical block list
using the native HTML5 Drag and Drop API (`draggable`, `onDragStart`
/ `onDragOver` / `onDrop`) for reordering and for dragging a catalog
entry onto the canvas, plus a "+ Add" click-to-add fallback button on
every catalog card (keyboard/touch accessible, and exercised by tests
without simulating native DnD). Visually it extends
`PipelineDiagram.tsx`'s existing vocabulary (vertical flow, small SVG
connector, card-per-step, category color chips) so the *editable*
pipeline reads as a natural sibling of the *fitted* pipeline diagram
users already see on `RunDetail`/trial pages — zero new dependency, and
zero new visual language for users to learn.

If a future sub-project needs genuine branching (e.g. a
`ColumnTransformer`-style fork in the visual editor, not just at fit
time), that's the point to revisit React Flow — call it out in
Section 6 (follow-ups).

### 2.2 Resolving `PipelineSpec.dataset_id` back to a `DataSource`

`PipelineSpecResponse` only carries `dataset_id` (FK → `datasets`, a
snapshot/version of a `DataSource`). The editor needs the *raw*
`DataSource.id` for two things: profiling columns (`GET
/data-sources/{id}/profile`) and executing
(`PipelineSpecExecuteRequest.data_source_id`). There is no `GET
/datasets/{id}` endpoint and none is in scope to add (backend is
sub-project A's surface).

**Decision:** resolve client-side, cheaply in the common case:

1. When *creating* a spec, the create flow already knows the
   `DataSource` the user picked — remember the mapping
   (`dataset_id → data_source_id`) in `localStorage` immediately.
2. When *opening* an existing spec (e.g. after a reload, or a spec
   created in another browser), fall back to scanning: list the
   workspace's data sources, call `GET
   /data-sources/{id}/datasets` for each until one contains a
   `Dataset.id` matching the spec's `dataset_id`, then cache that
   result the same way.

This keeps the feature fully self-contained on the frontend. The
scan is O(number of CSV data sources in the workspace), which is small
in practice (a handful per workspace). A documented follow-up (Section
6) is to add `data_source_id` directly to `PipelineSpecResponse` on the
backend so this resolution step can be deleted entirely.

### 2.3 Where blocks get "execution status"

`PORPUSE.md`'s block spec asks for "execution status / duration" per
block. The engine emits `EventKind`s at the level of the whole
preprocessor and per-model `Trial` (with real `status`/`duration_ms`),
but **not** per individual transform step inside the compiled
`sklearn.Pipeline`. Fabricating step-level timing would mean inventing
data the backend doesn't have.

**Decision:** be honest about what's real.

- Transform blocks show **validation state** (from the last
  `/validate` call, keyed by `step_id`) — this is real, per-block, and
  exactly what the backend can tell us.
- The **model-selection block** shows real per-`Trial` status,
  duration, and metrics once a `Run` has been dispatched from the
  current spec version, by polling `GET /runs/{run_id}/trials` (same
  data `TrialsCard`/`WorkerLoadCard` already use on `RunDetail`) — this
  is the one place granular execution data genuinely exists.
- A "Runs from this pipeline" list on the editor page links out to the
  existing `/runs/:runId` page (`RunDetail.tsx`) for the full
  polling/leaderboard/event-log experience, rather than re-implementing
  that UI a second time.

### 2.4 Column-scope picker doesn't simulate schema evolution client-side

Steps with `changes_columns: true` (encoders, PCA, drop-columns, …)
change the column set available to *later* steps. The backend already
computes this precisely via `simulate_schema` inside `/validate`
(`remaining_columns` in the response). Re-implementing that simulation
in the browser would duplicate business logic and risk drifting from
the engine's real behavior.

**Decision:** every block's column-picker offers the dataset's
original column list (from the profile endpoint), with the target
column excluded. `remaining_columns` from the last `/validate` call is
surfaced as an informational footer ("N columns remain after this
pipeline"), and any step that references a column the engine can't
resolve shows up as a validation error on that block (real backend
error, not a guess). This is a deliberate simplification — documented
here rather than silently shipped.

### 2.5 Routing

New pages, following the existing `pages/` + `App.tsx` convention:

- `/workspaces/:wsId/projects/:projectId/pipeline-studio` — list of
  `PipelineSpec` families for the project (latest version each), "New
  pipeline" creation dialog.
- `/workspaces/:wsId/projects/:projectId/pipeline-studio/:specId` —
  the editor itself.

Linked from `ProjectDetail.tsx`'s header, next to the existing
Analyses / Notebooks / New experiment actions.

## 3. Component breakdown

```
pages/PipelineStudioList.tsx      project-scoped list + create dialog
pages/PipelineStudio.tsx          the editor page (data loading, save/
                                   validate/execute actions, layout)

components/StepCatalogPanel.tsx   catalog browser, grouped by category,
                                   drag source + click-to-add
components/PipelineStudioCanvas.tsx
                                   the linear chain: dataset node, step
                                   blocks (drag-reorder via native DnD),
                                   model-selection node, result node
components/PipelineStepBlock.tsx  one block's card (icon / name /
                                   description / param+column summary /
                                   validation state / enabled toggle /
                                   duplicate / delete / select)
components/StepParamInput.tsx     kind-dispatch widget for ParameterCard
                                   (mirrors DynamicForm's ParamInput,
                                   extended with columns / model_id /
                                   metric_id / list / unknown kinds)
components/StepConfigPanel.tsx    side panel: param form (via
                                   StepParamInput) + column-scope
                                   checkboxes for the selected block
components/ModelSelectionPanel.tsx
                                   single vs. compare-N model picker,
                                   sourced from describe/models +
                                   describe/metrics
```

Data-fetching lives in the page components (TanStack Query, same
pattern as every other page); the components above are presentational
+ local-callback, matching the rest of the app.

## 4. Types / API additions

`api/types.ts`: `StepParamKind`, `StepParameterCard`, `StepCard`,
`PipelineSpecStep`, `ModelSelection`, `PipelineSpecRead`,
`PipelineSpecValidateResponse`, `PipelineSpecValidationError`.

`api/endpoints.ts`: `pipelineStepsApi.catalog()`, `pipelineSpecsApi.{
listForProject, create, get, versions, update, validate, execute }`.

No changes to any existing type or endpoint — purely additive.

## 5. Testing

Vitest + Testing Library, matching existing density (`DynamicForm.test.tsx`,
`ExperimentDesignerModal.test.tsx`): pure-function tests for block
array operations (reorder/duplicate/delete/toggle), widget-dispatch
tests for `StepParamInput`, and component tests for the catalog panel,
config panel, and the canvas's drag/click-to-add/select interactions,
with `@/api/endpoints` mocked the same way the existing modal tests do
it.

## 6. Follow-ups (out of scope here)

- Add `data_source_id` to `PipelineSpecResponse` on the backend so
  Section 2.2's client-side resolution can be deleted.
- If the editor ever needs genuine branching (parallel column-transformer
  style forks visualized at design time, not just compiled at fit
  time), revisit `@xyflow/react` — the linear-chain assumption behind
  Section 2.1 would no longer hold.
- Per-step execution timing would require the engine to emit an event
  per compiled pipeline step during `fit`, not just per Trial.
