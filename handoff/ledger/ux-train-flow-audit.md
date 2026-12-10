# UXFLOW audit: train flow walkthrough (Phase A, no product code changed)

Date 2026-11-29. Images: pycaret-api:rc-45390d02 / pycaret-web:rc-45390d02, isolated stack, Spanish UI, brand-new account, real Chromium (1366 and 390 px). Scripts and raw shots: `C:\Users\Jahir\AppData\Local\Temp\qa\uxflow\` (e1..e10.mjs, o1..o10). Key shots copied to `qa-shots\uxflow\` (names `aNN-*.png`, cited below). Only bootstrap used the API; CSV upload, project, pipeline, models, train, results were all clicked through the UI.

Journeys covered: (1) empty workspace to Results with own CSV; (2) Results back to Models, change, retrain, find the first run, compare; (3) browser Back at each stage, reload mid-training, open from Pipelines list / Ejecuciones / Modelos; (4) use-case card vs "Nuevo pipeline"; (5) leave with unsaved changes and return.

Overall: the stage rail (1 Datos ... 6 Desplegar) with "Estás aquí", the green checks and the "Atrás/Siguiente" footer is a good skeleton and the pages are compact. The loss of orientation comes from four things: (a) the same word means different places, (b) "version" and "run" are invisible, implicit objects whose identity changes under the user's feet, (c) there are two or three different entries and two different results screens, (d) training state is shown differently depending on how you arrived.

Severity: H = user loses the thread or may lose work / wrong mental model; M = hesitation or wrong click; L = polish.

## Confusions

1. **Ambiguous labels: sidebar "Datos / Pipelines / Modelos" vs stage rail "1. Datos / 3. Modelos".** [a05, a06] Sidebar "Modelos" is the model registry; rail "3. Modelos" is "which algorithms to try". Two items called "Modelos" are visible at once; my own script clicked the wrong one. The user expects "Modelos" in the rail to be where he is; the sidebar one throws him to `/models?project=` (loses the pipeline). Also "Datos" (sidebar page "Conjuntos de datos / Fuentes de datos") vs "1. Datos" (read-only summary of the dataset). H.

2. **A new pipeline lands on step 2 Columnas, a use-case lands on step 4 Entrenar.** [a05 vs a23] Same studio, two entry points, two different first screens. From "Nuevo pipeline" the user never sees step 1 and is not told what to do next (page just shows a big column table and one hidden "Siguiente: Modelos" at the bottom). From a use case he is dropped in the last-but-two step with everything pre-done and 5 transformations he did not choose. Expected: one predictable start ("Paso 1 de 4: Datos ok, ahora Columnas") for both, with a one-line "what you are here for". H.

3. **Training silently creates a new version; the id in the URL and the "v" selector change.** [a09, a09b, a13] User did not press "Guardar versión" (it was blue, "Cambios sin guardar"). After "Entrenar" it reads v2, "Todo guardado"; the URL pipeline id changed (09e6 to 6069 to a36c on the second train). Only a tiny grey line under the button ("Tus cambios sin guardar se guardan antes como una nueva versión") explains it, and it appears only on the Entrenar page. Expected: either an obvious toast ("Guardado como v2 y entrenando") or no versions at all for a first-time user. Every old link (bookmark, Back) now points at an older version. H.

4. **Opening an older version URL shows runs and state of the newest versions.** [a19] URL of v1 (models "Ninguno elegido") shows "4. Entrenar: Última ejecución lista", "5. Resultados: 2 ejecuciones" and a run trained with v2, and the place restored is `?step=results&tab=compare` of another run. The user cannot tell that this screen is v1 and the results are of v2. Expected: a banner "Estás viendo la v1 (antigua). La más reciente es v3. Abrir v3". H.

5. **Results are shown under the current version selector, not the run's version.** [a14] After switching to "the first run" (v2 run) the header selector says `v3` and the rail says "3. Modelos 4 elegidos" while the table lists 3 models. Header, rail and body disagree; nothing says "this run used v2". The run dropdown text "30 nov 2026, 1:47 · v2 · completada" is the only clue. H.

6. **Runs have no name, number or label.** [a17, a14, a18] Two runs are both called "Predecir abandono" and are told apart only by a timestamp; the "first run" is found by reading "1:47 · v2" in a dropdown. List shows "rf@auto rf" (internal id) as best model and "Accuracy" (English) as metric. Expected: "Ejecución 1 · v2 · 3 modelos · mejor: Random Forest 0,90". H.

7. **No run-to-run comparison.** [a15] "Comparar" compares two models of the same run (A vs B). The user who changed the models and retrained (journey 2) expects "compare run 1 vs run 2". Also metrics show English labels (Accuracy, Recall, Prec.) next to Spanish ones (Exactitud, Sensibilidad) on the same app. "Comparar versiones" in the header is a third compare concept. H for journey 2.

8. **Two different results pages.** [a11 vs a18] Studio "5. Resultados" (tabs Ranking/Comparar/Gráficos, link "Abrir la página de esta ejecución" with external-arrow icon) and the full run page `/runs/:id` (adds Entrenamiento, Comentarios, Versiones promovidas, collapsed icon-only sidebar). The run page has a different layout, no stage rail, breadcrumb "Ejecuciones > Ejecución #ad5bfe" and no path back to the pipeline except a small blue link "Predecir abandono v3". "Abrir ... ↗" suggests a new tab. M-H.

9. **Training overlay hides the work; reload shows a different screen.** [a09 vs a25] At start the content is replaced by an animated-network card ("Entrenando, Algoritmo 1 de 3 · lr", "Ejecutar en segundo plano", "Cancelar") — nice, but after a reload mid-training the overlay is gone: you see the Entrenar page with the "Entrenar 3 modelos" button still enabled (can start a second run) and below it a raw event log ("Trained rf", "TRANSCURRIDO 18,0 s", grey skeleton rows, English strings) and no Cancel. The "Ejecutar en segundo plano" button no longer exists. H.

10. **"Back" during training goes to the previous step, training goes on invisibly.** [a10] Browser Back from Entrenar lands on Modelos with a thin pill "Entrenando · 2 de 2  Ver" (small, easy to miss) and the rail says "4. Entrenar En marcha pendiente" while "3. Modelos" says "Estás aquí". Good that it does not cancel, but the user is editing a pipeline whose edit will fork a new version while a run is running; no warning. M.

11. **History: each stage change is a history entry and Back leaves the studio too soon.** [a10 and where-log] Columnas to Modelos to Entrenar gives three entries; after two Backs from Modelos the user is on the Pipelines list (the create-dialog redirect replaced nothing). Expected: Back inside the studio goes one stage back; after the first stage it leaves. Today consistent but unannounced; the footer "Atrás: X" and browser Back do the same thing, but "Atrás" after training at Results goes to Entrenar (the train form again) not to the previous place. L-M.

12. **Leaving with unsaved changes: no prompt, silent draft, confusing banner.** [a20, a21, a22] Clicking sidebar "Pipelines" with "Cambios sin guardar" leaves without any dialog (the `leave.title` dialog never showed). On return a long blue banner says "Recuperamos tus cambios sin guardar del 30 nov 1:49. Se hicieron sobre la versión 1 y después se guardó la versión 3. No se reemplaza nada: al guardar se pregunta antes y la versión 3 se conserva." This is correct but written for a version-control user. The same banner also appears right after using browser Back/Forward inside the same session (a22), when nothing was lost, as if something had failed. H.

13. **Pipelines list says "0 pasos" and V3 but nothing about training.** [a16, a26] Row shows name, task chip, step count, version, date. No "last run: running / Random Forest 0,90 / never trained", no stage. Clicking it reopens the remembered place (a stale `?step=results&run=...&tab=compare`), not the pipeline overview. During a run the list gives no sign. M-H.

14. **Entry points to start a pipeline are inconsistent and the empty state points the wrong way.** [a01, a28, a31, a02] Empty pipelines page shows "Crea tu primer pipeline" and "Siguiente paso: Entrénalo" (training is not possible yet: no data). With data in place there is a "Nuevo" dropdown with "Nuevo pipeline" and "Asistente de entrenamiento rápido" (a third way, not obvious how it differs). Project summary says "Siguiente paso: Datos" in small grey text. "Añadir datos" (summary) vs "Agregar datos" (Datos page) vs "Subir un CSV" (in the dialog). M.

15. **New pipeline dialog does not help the first-time user.** [a03, a04] With one dataset it still shows "— elige una fuente de datos —"; the target column "Objetivo" appears only after choosing it; the primary button is disabled with a grey hint under it. Task defaults to "Clasificación" with 5 technical options (Clustering, Anomalías, Serie temporal). Expected: auto-select the only dataset, guess/suggest the target (last column), explain task in plain words ("Predecir una categoría: sí/no, tipo A/B/C"). M.

16. **Models step is a 23-item list with nothing preselected and no recommendation.** [a06] User is a developer not doing ML; "Ada Boost", "Quadratic Discriminant Analysis", "SVM - Radial Kernel" mean nothing. The page's own help tip and the cross-validation panel add jargon. Starting at 0 selected makes step 4 say "Elegir al menos un modelo" (a07). Expected: a "Recomendados" preset (3-4 models, preselected) and "Todos" hidden under a toggle. Also a floating "Aplicado a 1 columna. Deshacer" toast sits on top of the list. M-H.

17. **Entrenar with nothing chosen is reachable and shows a primary "Siguiente: Resultados".** [a07] "Entrenar 0 modelos" disabled, but "Siguiente: Resultados" is a big blue primary button leading to an empty "Primero entrena" screen; both CTAs are the same colour (a23 too). The red "Elige al menos un modelo" and the link "Ir a Modelos" are good but the primary button points the wrong way. M.

18. **Entrenar page gets very long after the first run; Results are duplicated inside it.** [a13] Under the train form there is "Entrenamiento de este pipeline", run picker, "Ver sus resultados", "Abrir la página de esta ejecución" and a "Cómo se entrenó" table. User who wants "train again" must scroll; user who wants results has "5. Resultados" and also this. The run picker appears on Entrenar and on Resultados (two places to change which run is active). M.

19. **"Guardar versión" is persistent and blue even though training saves automatically; also hidden on phone.** [a09/a20, a30] User cannot tell what is the difference between "Guardar versión" (adds a label field "p. ej. escalé ingresos, quité el id") and "Entrenar". On 390 px it moves into the "..." menu (greyed) and "Comparar versiones" disappears, so on phone there is no visible save/version at all. M.

20. **Phone: stage rail becomes a half-clipped tab strip; Pipelines is not in the bottom bar.** [a12, a29] The strip starts mid-word ("elos") and ends in "6." with no scroll hint; a back arrow in the top bar (where does it go?) next to a project switcher and truncated breadcrumb "Abandono d..." ; bottom bar has Resumen, Datos, Ejecuciones, Despliegues, Más (Pipelines hidden under Más). Floating "IA" button covers the last row/CTA ("Ver los últimos resultados"). M.

21. **Names collide: project, pipeline and dataset share one name.** [a23] Use case "Abandono de clientes" creates project "Abandono de clientes", pipeline "Abandono de clientes" and dataset "caso_abandono": breadcrumb reads "Tienda QA > Abandono de clientes > Pipelines > Abandono de clientes". Sidebar shows project switcher "Elige un proyecto" on the use-case pages while the sidebar highlights "Proyectos". M.

22. **Cookie banner and first-run card cover the first screen; guide is on a 4-item list that does not start the flow.** [a32] "Primeros pasos 0 de 4" has the good CTA ("Probar un conjunto de datos de ejemplo") but "Crear tu primer proyecto" below and "Nuevo proyecto" top-right compete with it; steps are not links. L-M.

23. **Mixed language/jargon on the path.** Run list best model "rf@auto rf", live log lines "Trained rf" (English), "Línea base" row, "Folds de CV", "K-fold estratificada", "Columna de grupo" on the Models page, and "Validado sin fuga de datos" on Results. HelpTips exist but the first-time user meets raw terms before the explanation. L-M.

24. **"Atrás" semantics.** "Atrás: Datos" (rail footer) goes to the previous stage; "Volver a todas las columnas" (stepEditor) and "Volver a los resultados" (resultsStage) go up a level; browser Back goes through history; top-bar arrow on phone is a fourth. After training finishes the user lands on Results with no way to see "what just happened" (it auto-jumps with no toast). The training-complete jump (Entrenar to Resultados) is not announced. M.

25. **Sidebar highlights do not follow the object.** Pipeline pages keep "Pipelines" active; run pages (`/runs/:id`) lose the labelled sidebar entirely (icon rail) and show a different top-left layout, so "where am I" changes shape between the two result views. M.

## Proposed fixes (impact / effort, cheapest first)

### A. Small copy / position fixes (hours)
1. Rename rail item "3. Modelos" to **"3. Algoritmos"** and sidebar "Modelos" to **"Modelos guardados"** (or "Registro"); rail "1. Datos" to **"1. Datos del pipeline"**. Kills #1.
2. After auto-save on train: toast "Guardado como v2 · entrenando" and keep it 4 s; put the "Tus cambios sin guardar se guardan antes como una nueva versión" line **above** the train button, not below. (#3)
3. Shorten and rephrase the draft banner: "Seguimos donde lo dejaste: tus cambios sin guardar. [Descartar]" and show the version detail only in a "Detalles" expander. Show it only when the draft is older than the session. Show the leave-guard dialog that already exists. (#12)
4. Make "Siguiente: Resultados" secondary/disabled (with text "entrena primero") until a run exists; primary CTA on Entrenar = "Entrenar N modelos". (#17)
5. Hide "Entrenar N modelos" while a run is running; replace by "Entrenando... [Ver] [Cancelar]". Translate the live log lines and hide raw ids ("rf@auto") behind friendly names. (#9, #23)
6. Empty-pipelines hint: "Siguiente paso: añade datos" when no dataset; unify "Añadir/Agregar datos". Move "Entendido" cookie bar out of the way after first click (it is dismissed in prod; check first-visit overlap). (#14, #22)
7. Phone: add a `n/6` chip to the stage strip ("Paso 4 de 6 · Entrenar"), scroll the active tab into view, add "Pipelines" to the bottom bar replacing "Datos" inside a project; raise the IA bubble above the CTA row. (#20)
8. Run labels: "Ejecución 2 · v3 · 4 modelos · mejor Random Forest 0,90" everywhere (run picker, list, run page title), English metric names to Spanish (Accuracy/Recall/Prec.). (#6, #7 partly)

### B. Medium (a day each)
9. **Persistent context header** on every studio screen and on the run page: `Churn tienda / Predecir abandono / v3 / [Ejecución 2]` with chips that are links, and a yellow strip when the thing shown is not the newest ("Viendo v1 (antigua) · Abrir v3"; "Resultados de la ejecución 1, entrenada con v2"). (#4, #5, #8, #25)
10. **Run list/picker as first-class**: add a "Ejecuciones" sub-tab inside "5. Resultados" with a table (run #, version, models, best, date) and a **run vs run** compare (check two rows, "Comparar ejecuciones"). Keep model-vs-model compare in the ranking. (#6, #7, journey 2)
11. **Pipelines list rows with state**: `Predecir abandono · v3 · Última ejecución: 0,90 · Entrenando 2/3`; the row opens the pipeline at the *stage that needs attention* (not the remembered stale place). (#13)
12. **Same landing for every entry**: both "Nuevo pipeline" and use case open at the stage rail with a one-line coachmark ("Paso 2 de 4 · Revisa cómo se preparan tus columnas · Siguiente: Algoritmos"); the use case comes with a short "Hecho por ti: 5 transformaciones, 3 modelos. Ver / Cambiar". (#2, #21)
13. **Training state is one component**: the overlay card is always shown when a run is active (also after reload, also from another stage as the thin pill, but bigger, with "Ver"). Auto-jump to Resultados with a toast "Listo: mejor modelo Random Forest 0,90". (#9, #10, #24)
14. **New pipeline dialog smart defaults**: preselect single dataset, suggest target from last column / name, plain-language task chooser with 3 cards (Predecir una categoría / un número / agrupar). (#15)

### C. Structural (a few days)
15. **Collapse "Guardar versión" into a quiet "Versiones" menu**, and make Entrenar the only primary action; auto-save drafts continuously ("Guardado hace 3 s") and create versions only on Train or explicit "Marcar versión". Removes the dirty/draft/leave-dialog triad. (#3, #12, #19)
16. **One results experience**: embed the run page content (tabs Entrenamiento, Comentarios, Promoción) inside the studio "5. Resultados", keep `/runs/:id` as a redirect to it with the pipeline rail. Breadcrumb always `Proyecto > Pipeline > Ejecución n`. (#8, #25)
17. **Models step with presets**: "Recomendado (4 modelos, ~30 s)", "Rápido", "Todos"; list collapsed under "Elegir a mano". (#16)
18. **Inline "Cómo se entrenó" removed from Entrenar**; Entrenar page = summary + train button + last-run strip (one line) linking to Resultados. (#18)

### Sketches

Context header (fix 9), same on rail pages and run page:

    Tienda QA / Churn tienda / Predecir abandono
    [v3 ▾]  [Ejecución 2 ▾]   Guardado hace 3 s          [Versiones ▾] [Entrenar 4 modelos]
    ---------------------------------------------------------------------------------
    ! Viendo la v1 (antigua) · Abrir la v3                       <- only when not newest

Stage rail with a coachmark and one primary action (fixes 4, 12, 13):

    1 Datos ✓   2 Columnas ✓   3 Algoritmos ●   4 Entrenar   5 Resultados   6 Desplegar
    -----------------------------------------------------------------------
    Paso 3 de 6 · Elige qué algoritmos probar
    [ ] Recomendados (4)  ...  Elegir a mano ▸
                                  [Atrás: Columnas]  [Siguiente: Entrenar]   <- secondary until valid

Training state, same everywhere (fix 13):

    +-----------------------------------------------+
    | Entrenando · algoritmo 2 de 3 · quedan ~8 s    |
    | [Seguir en segundo plano]      [Cancelar]      |
    +-----------------------------------------------+
    (on other stages: a sticky bar with the same text + [Ver])

Pipelines list row (fix 11):

    Predecir abandono  [clasificación]  v3 · 2 ejecuciones
    Última: Random Forest 0,90 (hace 5 min)  ·  Entrenando 2/3   [Abrir ▸]

Run picker + run vs run (fix 10), inside 5. Resultados:

    Ranking | Comparar modelos | Comparar ejecuciones | Gráficos
    Ejecución  ☑ 1 · v2 · 3 modelos · 0,90    ☑ 2 · v3 · 4 modelos · 0,91   [Comparar]

Phone stage strip (fix 7):

    < Predecir abandono          [Más ⋯]
    Paso 4 de 6 · Entrenar    ●●●●○○
    ------------------------------------------
    bottom bar: Resumen  Pipelines  Ejecuciones  Despliegues  Más

## Recommended order of work
1. Fixes 1, 2, 3, 4, 5, 8 (labels, toast, banner, CTA states, run labels): one small PR, high impact on "se pierde".
2. Fix 9 (context header with version/run banners) and 11 (list state).
3. Fix 13 + 12 (one training component, one landing).
4. Fix 10 (run vs run) and 17 (model presets).
5. Structural 15/16/18 after a second walkthrough.

## Not covered / caveats
- Training in these runs took 12-18 s, so overlay behaviour with long runs, cancel, and queue wait were not exercised; reload mid-training was tested on the use-case pipeline (a25) only.
- Deploy stage (6) and the Modelos registry after promotion were not walked (no promotion done).
- Dark mode, tablet width, keyboard-only navigation not checked.
- Raw per-step output of the script is in `qa\uxflow\e9.log` and `e10.log` (WHERE lines show URL, active stage and version for each step).
