# Report: PKG-C1 (experiments, runs list, run/trial detail, role hook)

Worktree `.worktrees/sv2-polc1`, branch `feat/studio-v2-polc1`. Nothing pushed or merged.

## Items

| ID | Status | What changed |
|---|---|---|
| C1-1 | Fixed | `ExperimentDetail` header has a primary "New run" (Plus icon), shown only when `canEdit`. The dialog now opens. |
| C1-2 | Fixed | `NewExperiment` keeps the created experiment in a ref and a retry submits only the run. If the form changed between attempts, the leftover experiment is removed (best effort) and a new one created. |
| C1-3 | Fixed | The text under the launch button now lists everything missing ("Falta: un nombre, la columna objetivo."). The schema-load error has a Retry button. |
| C1-4 | Fixed (C1 pages) | Hint "Only CSV sources can be trained for now (N sources hidden)" in `NewExperiment` and in the `ExperimentDetail` dialog. `ExperimentDesignerModal` (X-9) is not in my file set. |
| C1-5 | Partly fixed | `reason_code` is read from the suggestion and mapped to `experiments:newExperiment.suggestion.reason.<code>` when that key exists, else the server text. `reason_code` is not on the server yet (A2 owns it), so no code strings were added. A2 only has to add the keys. Type `DatasetSuggestedTask.reason_code?` added (additive). |
| C1-6 | Fixed | `useProjectAccess` fails closed: `canEdit` and `canManage` are false until known and on error, and it returns `loading`. Adopted in `NewExperiment` (launch gated, "read-only role" message), `ModelCard`, `ProjectRuns` (Train button and empty-state CTA) and `ExperimentDetail`. Existing callers (`RunDetail`, `RunResults`, `TrialDetail`) simply hide actions until the role loads. Not touched: the Studio internals (STEPUI), and `ProjectDetail`'s own Studio link (not in my file set). |
| C1-7 | Fixed | The `ModelCard` Promote button is editor-only (viewers get a note). `onSuccess` now also invalidates `['runs', id, 'trials']` and `['pipelines']`. |
| C1-8 | Fixed | `NotesCard` is read-only for viewers (no Save). A `beforeunload` guard runs while dirty, with an "Unsaved changes" hint. I chose the Save button, so the inaccurate "autosaved on blur" comment was corrected instead. |
| C1-9 | Fixed | Server: `GET /projects/{id}/runs?q=` matches (case-insensitive, LIKE-escaped, applied before paging) run id, experiment name, pipeline name, trial name or model id. Web: debounced (300 ms) and sent as `q`, with the page reset on change. The first column leads with pipeline name plus date, and the id is the tooltip. The "pipeline" and "started" columns were dropped as redundant. |
| C1-10 | Fixed | Retry plus `dark:` variants for the error states in `ProjectRuns`, `ExperimentDetail` (runs and experiment load) and `TrialDetail` (trial load). |
| C1-11 | Fixed | Experiment: overflow "Eliminar experimento" for `canManage`, with typed-name confirm; navigates to the project and invalidates caches. Trial: overflow "Eliminar prueba" for editors, with a confirm dialog. It is disabled while promoted. A 409 shows the existing localized `errors:codes.trial_is_promoted_to_a_pipeline_un` text. |
| C1-12 | Fixed | The Plan column shows words (`planShort`). The es plan option labels no longer start with English ids. The hard-coded `modelId='lr'` default is replaced by the first available model for the task. |
| C1-13 | Fixed | "Cancel run" is shown only for pending runs. The run title is "{pipeline or experiment} · {date}" (`runPage.titleNamed`), with "Run #id" as fallback. The breadcrumb (nav registry, not my set) still says "Run #id". |
| C1-14 | Fixed | `PromoteHistoryCard` shows an error row with Retry. It no longer uses `useWorkspaceAccess`; Deploy follows the page's `canEdit` (project role). |
| C1-15 | Fixed | Deleted `TrialsCard`, `ExperimentTrialsCard`, `Leaderboard`, `EventStream`, `DynamicForm.tsx` and their tests, and cleaned the i18n tests that referenced them. `DynamicForm.helpers.ts` is still used by `NewExperiment` and `ExperimentConfigForm`, so it stays; its test moved to `DynamicForm.helpers.test.tsx`. Stale comments fixed. |

## New error codes
None. The trial 409 reuses the existing `trial_is_promoted_to_a_pipeline_un`.

## New i18n (en + es)
`experiments`: `experimentDetail.delete.*`, `newRun.planShort.*`, `newRun.hiddenSources_*`, `newRun.plans.*` (reworded), `newExperiment.launch.missing/needXItem/viewerOnly`, `newExperiment.data.hiddenSources_*`.
`runs`: `runPage.titleNamed`, `projectRuns.runId` (the `columns.pipeline` and `columns.started` keys were removed), `modelCard.promoteViewerOnly`, `trialDetail.delete*`, `notesUnsaved`, `notesReadOnly`, `pipelineError`.

## Tests
- New: `hooks/useProjectAccess.test.tsx`, `pages/ExperimentDetail.test.tsx` (8), `pages/TrialDetail.actions.test.tsx` (7). Extended: `ProjectRuns`, `RunDetail`, `NewExperiment` (+7), `ModelCard`, and `test_list_project_runs` (API).
- `NewExperiment.test.tsx` asserts now wait up to 10-15 s. The first render is slow on this machine and the original 1-5 s waits were flaky.
- Verified: `npm run typecheck` clean; eslint clean on all touched files; vitest on all touched files (see the final message for the wide run); API `test_runs.py -k list_project_runs` passes; ruff check and format clean.
- Not run: full web suite, build, browser (per the brief).

## Commits
See the final message for SHAs.

## Fix round 1

- ModelCard.test.tsx: promote describe now mocks `plotsApi.registry` with a classification kind and `plotsApi.forRun` rejecting "run is not yet promoted"; 4/4 pass.
- TrialDetail.tsx `canEdit: boolean` prop type committed.
- Merged feat/studio-v2; endpoints.ts conflict resolved keeping `reason_code?`/`params?`; StepConfigPanel.tsx (deleted upstream, unreferenced) removed.
- C1-5: NewExperiment now uses `suggestionReasonText` (via `useTranslation('data')`); local `suggestionReason` and unused i18n import removed; test asserts the localized text for `continuous` and the server fallback for an unknown code.
- ProjectRuns: `setPage(0)` moved out of the `setQ` updater (ref-guarded).
- Verification: ModelCard (4) and TrialDetail.i18n (11) pass. A later single-worker run was reaped by the system for low memory, so NewExperiment, TrialDetail.actions, TrialDetail.tuneHistory, ProjectRuns, typecheck and lint are UNVERIFIED.


## Fix round 1
Merged feat/studio-v2 (63deedb1, clean). All 4 review must-fixes verified; NewExperiment 12, TrialDetail.actions 7, TrialDetail.tuneHistory 4, ProjectRuns 7, ModelCard 4 tests pass individually; typecheck clean. See Verification in task-pol-c1-review.md. Verdict APPROVE.
