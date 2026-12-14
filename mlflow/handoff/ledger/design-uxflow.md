# Design note: UXFLOW (train flow), branch feat/studio-v2-uxflow

Source: `ux-train-flow-audit.md`. Frontend almost only; one additive API field.

## Part A (proposals 1-4)

| Audit # | Change | Where |
|---|---|---|
| 1 | Rail step 3 is "Algoritmos / Algorithms"; sidebar and registry page are "Modelos guardados / Saved models" | `stages.names.models`, `nav.sections.models`, `nav.crumbs.models`, `registeredModels.title` |
| 3 | Training that auto-saves a version says so ("Guardado como vN. Entrenando…"); the "your changes are saved as a new version first" line sits above the Train button | `NoticeToast`, `ReviewStage`, `PipelineStudio.trainAction` |
| 12 | Restored-draft banner is one sentence; the long version note is under "Detalles". The leave dialog is unchanged (it still asks whenever this browser could not keep the edits) | `DraftBanner` |
| 17 | "Siguiente" is a plain button while the next step has nothing to show (no model chosen, no run yet) | `StageNav nextMuted` |
| 9/10 | One training component: full panel on Train (also after reload / when a run is already in flight), strip on every other step with progress, Ver, Cancelar, and a notice "Entrenamiento listo [Ver resultados]". The Train button is disabled and says "Entrenando…" while a run is in flight | `TrainingChip`, `TrainingOverlay`, `PipelineStudio` (`liveRunId`, `chipRunId`) |
| 6 | Runs are "Ejecución n · vX" in the picker; project run list shows the version, translates `rf@auto` to "Random Forest (Automática)" and metric names | `PipelineRunPicker`, `runLabels.ts`, `ProjectRuns`; API: `ProjectRunItem.pipeline_spec_version` (additive) |
| 4/5 | Banners: "older version open (newest vN)" and "this run was trained with vX; vY is open", each with the way there | `VersionContext` |
| 13 | Pipelines list: never trained / training / latest of N runs + best model + metric; the row opens at Resultados when trained, else Entrenar; empty state points to uploading data when there is none | `PipelineStudioList` |
| 2 | New pipeline and use case open with the same first-visit note (`?welcome=new|case`, dropped on the next step change). They still open on different steps: columns (new), train (use case: everything is ready) | `StageCoach` |
| 7 | "Comparar ejecuciones" tab in Resultados: best model of run A vs run B, metric by metric, with change | `RunsComparePanel` |
| 16 | "Recomendados" bar on the algorithms step (lr, rf, gbc / gbr; kmeans; iforest) | `AlgorithmsStep`, `recommendedIds` |
| 20 | Phone: "Paso n de 6 · Nombre" above the step tabs; bottom bar is Datos, Pipelines, Ejecuciones, Despliegues (Resumen moves to Más) | `StageTabs`, `MOBILE_TAB_SECTIONS` |

Decisions: the leave dialog does not appear for edits the browser keeps as a draft (existing, deliberate behaviour); the banner is therefore the only feedback and was shortened, not removed. The use case keeps landing on Entrenar (its page promises that).

## Part B (proposal 5, owner approved)

### 5a Autosave and versions

Existing mechanism reused: edits are kept as a *draft* (`usePipelineDraft`: localStorage at once, server `my-state` 2 s later, per user and per version). No PATCH is ever sent by typing, so no version is created by autosave. A version (PATCH `/pipeline-specs/{id}`) is created only (1) before every training run (`ensureSaved`), (2) by "Guardar como versión…" (optional message), (3) restore.

* Status: `SaveStatus` shows "Guardado · hace 3 s" / "Guardando…" / "Guardado en este navegador · sin conexión" / "Sin guardar" (browser cannot store), driven by `usePipelineDraft().state`.
* Versiones menu replaces the version select, the compare button, the blue "Guardar versión" button and the inline message field: lists versions with their messages, opens the diff dialog, "Restaurar esta versión", "Guardar como versión…" (dialog with message).
* Two tabs: the other tab's draft write (storage event) raises `OtherTabBanner`: bring theirs / keep mine (re-writes mine). Version saves keep `expect_latest` (409 `pipeline_changed_elsewhere`: "Abrir la última / Guardar de todos modos").

### 5b One results screen

* `/runs/:id` of a run that has a pipeline redirects (replace) to `.../pipeline-studio/<spec>?step=results&run=<id>&<original query>` (`?log=1` becomes `tab=log`). `/runs/:id/trials/:trialId` redirects with `model=<trialId>`. Runs without a pipeline (quick train, API) keep the existing run page as is (more than the minimal page asked).
* Results gains: `RunResultsHeader` (state, task, target, models, duration, start; Download menu; model card, register best, event log, cancel), tabs Entrenamiento (log / how it was trained) and Comentarios, the AI explanation and promoted versions under Ranking. The "open the run page" links are removed.
* ProjectRuns links go straight to the pipeline.

## Limits / open points
* Run number is the position among the pipeline's runs (picker); the project list shows the version only.
* RunDetail still contains the full page for pipeline-less runs (duplicate of the header code, `RunExtras` is shared).
