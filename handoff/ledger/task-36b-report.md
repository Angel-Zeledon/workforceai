# Task 36 phase B, group B report: Pipeline Studio and experiment setup

Branch `feat/studio-v2-t36b` (worktree `.worktrees/sv2-t36b`), base 67306f45,
fast-forwarded to `feat/studio-v2` b768af7e (formatFixed / formatBytes /
formatDuration) on the coordinator's request. Nothing pushed or merged.

## Status

Done. All group B files are converted to `studio` / `experiments` (en + es), every ★ formatting call is replaced with `@/i18n/format`, and each page/component group has a no-literal test. I did the `studio` namespace myself. Two sub-workers did `experiments` in parallel: E1 did the experiment pages and E2 did the algorithm/parameter/forecast components. I reviewed, verified and committed their work.

## Commits

- `8a6c2bb4` feat(web): translate the Pipeline Studio components (en, es)
- `f8a5c2e6` feat(web): translate the Pipeline Studio pages (en, es) with no-literal tests
- `7540974e` feat(web): translate the algorithm picker, parameter forms and forecast settings (en, es)
- `faa02f52` feat(web): translate the experiment setup pages (en, es) with no-literal tests
- `006179dd` merge `feat/studio-v2` (group A's `taskLabelKey`), at the coordinator's request
- `f42fe381` refactor(web): NewExperiment names the suggested task through group A's `taskLabelKey` (`data` ns)

## Scope converted

Namespace `studio`:

- `pages/PipelineStudio.tsx`, `pages/PipelineStudioList.tsx` (date via `formatDate(…, 'date')`)
- `components/PipelineStudioCanvas.tsx` (rows / cols via `formatInteger`, pluralised),
  `PipelineStudioRunStatus.tsx`, `PipelineDiagram.tsx`, `PipelineStepBlock.tsx`,
  `PipelineAssistantPanel.tsx`, `StepCatalogPanel.tsx`, `StepConfigPanel.tsx`,
  `StepParamInput.tsx`, `stepCategoryStyle.tsx`, `PipelineManagement.tsx`
- `PipelineStudio.helpers.ts` and `PipelineAssistant.helpers.ts` have no display text; unchanged.

Namespace `experiments`:

- `pages/NewExperiment.tsx`, `pages/ExperimentDetail.tsx`,
  `components/ExperimentConfigForm.tsx`, `ExperimentDesignerModal.tsx`,
  `ExperimentTrialsCard.tsx`, `Stepper.tsx`
- `components/DynamicForm.tsx` (+helpers), `ParameterField.tsx`, `AlgorithmCard.tsx`,
  `AlgorithmList.tsx`, `AlgorithmTuning.tsx`, `AlgorithmsStep.tsx` (+helpers),
  `ForecastSettings.tsx` (+helpers, T29)

Design notes:

- `stepCategoryStyle`: `CategoryMeta.label` became `labelKey` (catalogue key) +
  `rawLabel`; `categoryLabel(meta, t)` renders it. An engine category the UI does
  not know still shows its prettified id (API data). `RecommendationsPanel` (group C)
  uses only the icon/colours, so it is unaffected.
- `PipelineDiagram`: the composite frame labels `Pipeline`, `ColumnTransformer`,
  `FeatureUnion` are sklearn class names and stay literal; the category chips
  (Imputer, Scaler…) are translated.
- `AlgorithmsStep.helpers`: `tuningDisabledReason` returns keys; `taskLabel` became
  `taskLabelKey`. `ForecastSettings.helpers` adds `NO_DATE_NOTICE_KEY` and keeps the
  English `NO_DATE_NOTICE` export (deprecated) because `pages/RunResults.tsx`
  (group C) still imports it.
- English copy changes: plurals now agree ("Pipeline (1 step)" instead of "(1 steps)",
  "1 param configured"); the one existing assertion was updated.
  `AlgorithmTuning.test.tsx` now expects "3,600" (number formatted).

## Hyperparameter "?" tooltips

The tooltip framing is translated: section titles (What it is, Range, Effect,
Options, On / Off, Note), "Increasing:", "Decreasing:", "Allowed:", "Suggested
search range", "Default:", "Only used when …", the trigger's aria-label, and the
range/default hint under each field. The tuning and forecast "?" texts, which are
static UI copy, are translated too.

The per-parameter body text (what / range / effect sentences) comes verbatim from
`describe_model` (`ModelParameterCard.description`, `ParameterEffect.*`), so it stays
English. Guide §4 rule 7 says not to translate API text, and the web client cannot
translate it. Translating it needs server-side i18n of the engine's parameter
catalogue (a locale parameter on `describe_*`). That is outside this task, so I
flag it as a follow-up.

## Tests

New no-literal suites:

- `src/pages/studio.i18n.test.tsx` (13 tests): editor (canvas + catalog + runs + valid result, config drawer open, validation errors, time-series note, not found), list (empty + create dialog, rows + duplicate / delete / use-template dialogs + templates gallery), assistant diff, run status, pipeline diagram (+ unavailable), step param inputs, Spanish smoke.
- `src/pages/experiments.i18n.test.tsx` (10 tests): new-experiment states, experiment detail runs + setup tabs, designer form + advice + no-CSV state, trials card loaded + empty, config form incl. schema fallback, stepper, Spanish smoke.
- `src/components/algorithms.i18n.test.tsx` (9 tests): algorithm list/search, manual card with advanced params + help tooltip + tuning, Bayesian/timeout help, tuning disabled, time-series forecast settings with every "?" tooltip, parameter field help variants, dynamic setup form, Spanish smoke.

Every test waits for the loaded state (findBy / waitFor on real content) before `expectNoRawLiterals`.

Existing suites pass (PipelineStudio, PipelineStudioList, linkedDataset, studio components, AlgorithmsStep (+forecast), ParameterField, DynamicForm, AlgorithmTuning, NewExperiment, ExperimentDesignerModal, tabs, `i18n.test.tsx` parity). `npm run typecheck` is clean, and `npx eslint --max-warnings 0` is clean on every changed file. The leftover grep (JSX text + string props) only matches the sklearn class labels in `PipelineDiagram` and two `n >= low` comparisons. I ran the full `npx vitest run` before the second merge: 590/591 passed. The one failure is `deploy/BatchPredictPanel.test.tsx` ("uploads, polls until done…"), a group D file this branch does not touch. After the merge I re-ran all 19 group B test files plus parity: 228 tests, all passing. Typecheck is clean.

## Glossary additions

| English | Spanish |
|---|---|
| step category: Imputation / Scaling / Encoding / Outliers | Imputación / Escalado / Codificación / Valores atípicos |
| Imputer / Scaler / Encoder / Estimator / Passthrough | Imputador / Escalador / Codificador / Estimador / Paso directo |
| exogenous inputs | variables exógenas |
| unsaved changes | cambios sin guardar |
| Validate / Execute | Validar / Ejecutar |
| risk flags | alertas de riesgo |
| horizon (forecast) | horizonte de pronóstico |
| expanding / sliding (folds) | expansiva / deslizante |
| grid / random / Bayesian search | búsqueda en cuadrícula / aleatoria / bayesiana |
| risk flags | señales de riesgo |
| blended / stacked / ensembled | combinada / apilada / ensamblada |

"Pipeline Studio" stays as the feature name in Spanish too, like "PyCaret Studio".

## Shared files needed but not touched

- `pages/RunResults.tsx` (group C) imports the English `NO_DATE_NOTICE` from `ForecastSettings.helpers`. Switch it to `t(NO_DATE_NOTICE_KEY)` from the `experiments` namespace, then drop the deprecated export.
- `components/BackButton.tsx` (group E): it was English while this work was done and is mocked in the studio tests. After the merge it uses `useTranslation`.
- `components/RecommendationsPanel.tsx`, `TrainingOverlay`, `TrainingChip`, `WorkerLoadCard`, `CommentsPanel` (groups C/D/E) render inside the Studio editor and are mocked in its no-literal test. Their own groups cover them.
- Server: hyperparameter what / range / effect text (`describe_model`) needs a backend locale to become Spanish (see above).

## Not done

- No release-notes line. `docs/revamp/` is append-only and the guide asks for one
  only "if the plan asks"; leave it to the integrator.
