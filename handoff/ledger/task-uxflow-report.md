# Report: UXFLOW (train flow), branch feat/studio-v2-uxflow

Audit: `ux-train-flow-audit.md`. Design note: `design-uxflow.md`. Before shots: `qa-shots\uxflow\` (a01-a32). After shots: `qa-shots\uxflow-after\` (b01-b23), taken on images `rc-95dfed71` (parts A and B) with the same journeys (specs `f9.mjs`, `f10.mjs` in `C:\Users\Jahir\AppData\Local\Temp\qa\uxflow\`).

Commits (oldest first): `6e74bda4` part A, `17667c6e` its test fixes, merge of `feat/studio-v2-navfix`, `8ae9f8cb` phone tab bar, `edf629b9` draft banner wording (= "READY FOR IMAGES", part A alone), then part B (`2258ef46`, merge, `95dfed71` imaged, final `4a893cc9` with the walkthrough fixes). The first four sets can still ship alone (cherry-pick up to `edf629b9`).

## Part A: proposals 1-4 (copy, position, one training component, context)

Done (audit number in brackets):
* Names [1]: rail "3. Algoritmos / Algorithms"; sidebar, breadcrumb and registry title "Modelos guardados / Saved models". Compatible with the NAVFIX sidebar (merged, no conflict).
* Auto-save of a version on Train is announced ("Guardado como vN. Entrenando…") and the "se guardan antes como nueva versión" line is above the Train button [3].
* Short draft banner, long explanation under "Detalles"; the leave dialog is unchanged [12].
* "Siguiente" is a plain button while the next step has nothing yet [17].
* One training component [9, 10, 24]: full panel on Entrenar (also after reload or when a run is already in flight), a strip on every other step with progress, Ver, Cancelar (confirm), and a "Entrenamiento listo [Ver resultados]" notice; the Train button is disabled and reads "Entrenando…" while a run is in flight.
* Runs [6]: "Ejecución n · vX" in the picker (wider, so it is not cut off); project run list shows the version, translates `rf@auto` to "Random Forest (Automática)" and metric names. API: additive `ProjectRunItem.pipeline_spec_version` (+ test).
* Context [4, 5]: banners "older version open" and "this run was trained with vX; vY is open", each with the way there. Pipelines list shows never trained / training / latest of N runs + best model + metric, opens at Resultados or Entrenar, and the empty state points to uploading data when there is none [13, 14].
* Same first-visit coachmark for "Nuevo pipeline" and for use cases [2] (both still land on their own step: columns / train; deliberate, the use-case page promises Entrenar).
* "Comparar ejecuciones" tab (best model of two runs, change per metric, older on the left) [7]; "Recomendados" bar on the algorithms step [16]; "Cargando los algoritmos…" instead of "Ningún algoritmo coincide" while the catalogue loads (found in the walkthrough).
* Phone [20]: "Paso n de 6 · Nombre" above the step tabs; bottom bar is Datos, Pipelines, Ejecuciones, Despliegues (Resumen under Más).

## Part B: proposal 5 (owner approved)

### 5a Autosave and versions
* No new endpoint: the editor already kept edits as a draft (localStorage at once, per-user server state 2 s later). Typing never calls PATCH, so autosave creates no version. A version is made only before every training run, by "Guardar como versión…" (optional message) or by restore.
* `SaveStatus`: "Guardado · hace 3 s", "Guardando…", "Guardado en este navegador · sin conexión", "Sin guardar" (browser cannot store; the leave dialog then asks), "Todo guardado" when there is nothing outside a version. Driven by the new `usePipelineDraft().state`.
* "Versiones · vN" menu replaces the version select, the compare button, the blue "Guardar versión" button and the inline message box: lists versions with their messages, opens the diff dialog, "Restaurar esta versión", "Guardar como versión…" (dialog, shows the number it will get).
* Two tabs: when another tab of the same browser writes the same draft, `OtherTabBanner` offers "traer los de la otra pestaña" or "quedarme con los míos" before either overwrites the other. Version saves keep `expect_latest` (409 `pipeline_changed_elsewhere` with "Abrir la última / Guardar de todos modos"). Across different browsers/devices the existing newest-draft-wins sync applies, and a version save on top of a newer one is refused by the API.

### 5b One results screen
* `/runs/:id` of a run with a pipeline redirects (replace) to the pipeline's Results with the run selected and the query kept (`?log=1` becomes `tab=log`); `/runs/:id/trials/:trialId` redirects with `model=`. If the pipeline no longer exists the run page stays. Runs without a pipeline keep the full run page (`RunPage`, more than the minimal page asked for; the code is shared in `RunExtras`).
* Results gained: header with state facts (task, target, models, duration, start), Download menu, model card, register best, event log, cancel (confirm), tabs "Entrenamiento" (how it was trained, log) and "Comentarios", the AI explanation and promoted versions under Ranking. The "open the run page" links are gone (also from Entrenar); the project run list links straight to the pipeline.

## Tests
* Web: final full run `ALL` on `4a893cc9`: tsc and eslint clean, 208 test files and 1889 tests all passed.
* API: `test_runs.py` 7 passed and `test_error_codes.py` 7 passed on `17667c6e` ; on the final commit `4a893cc9`: `test_runs.py` 8 passed, `test_error_codes.py` 7 passed.
* New or changed tests: `uxflow.test.tsx` (labels, step-of, muted next, toast, banners, context, coach, save status, other tab, save dialog, run compare, recommended), `usePipelineDraft.test.tsx` (saving / saved / offline / failed, one send per burst), `TrialRoute.test.tsx`, `RunDetail.test.tsx` (redirects), `PipelineStudioList.test.tsx` (states), `TrainingOverlay.test.tsx` (strip cancel / finished once), existing suites moved to the Versions menu through `versionsMenu.testHelpers.ts`.

## Walkthrough (before/after)
* Reload mid-training now shows the same panel as at the start (b20); the list says "Entrenando…" (b21); the run link goes to the pipeline (b14); the save state is visible and calm (b16); the first-visit note and the restored note appear together on return (b17, fixed after: the note hides when the restored one is shown).
* Found and fixed after the walkthrough: Results header was squeezed on phone with a duplicate "completada" pill (b15); "Ningún algoritmo coincide" while loading (b18); run picker label cut off (b03); the run comparison listed the newer run first.

## Not done / not verified
* The fixes after the walkthrough (b15, b18, b03, compare order, note stacking) are not in `rc-95dfed71`, so they have not been seen in a browser; they are covered by tests only.
* No test of `RunResultsHeader` itself (many mocked hooks); it was exercised in the browser walkthrough only.
* Dark mode, long (minutes) trainings, cancel in a real run, two real browsers for the other-tab flow were not exercised; the other-tab flow is unit-tested only.
* `RecommendationsPanel.test` "Accept hands the engine step dict" failed once under load in an intermediate full run and passed in the final one (not touched by this work).

## Decisions for the owner
* Use cases still open on Entrenar and new pipelines on Columnas; both show the same note. Say if you want a single landing.
* Resumen moved under "Más" on the phone to make room for Pipelines.
* The leave dialog does not appear for edits the browser keeps as a draft (existing behaviour); the visible "Guardado · hace…" is the feedback instead.
* Pipeline-less runs keep the full old run page (not a reduced one).
