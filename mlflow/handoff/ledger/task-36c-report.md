# Task 36, phase B, group C (runs and results): report

Branch `feat/studio-v2-t36c`, worktree `.worktrees/sv2-t36c`. Not pushed or merged.

## Status

Done. Every file in the §8 group C list is converted to the `runs` namespace, in English and Spanish. That includes T29's `AnomalyScoreCard.tsx` and T30's tuning-history section in `TrialDetail.tsx`. Ad-hoc `toLocale*` / `toFixed` / `toExponential` formatting is replaced with `@/i18n/format` (`formatFixed`, `formatDuration`, `formatBytes`, `formatDateTime`, `formatDate`, `formatInteger`, `formatNumber`). A grep over the group's files finds none left.

`runs.json` has about 530 keys, and `es` mirrors `en` exactly (the parity test passes).

## Commits

| SHA | What |
|---|---|
| `b88412d5` | Components: TrialsCard, TrialActionDialog, ensembles, Leaderboard, training chart, chip and overlay, RunRunningCard, EventStream, EventLogDrawer, the AI cards, RecommendationsPanel, PlotlyFigure, AnomalyScoreCard. Adds `components/runs.i18n.test.tsx`. |
| `ff4324cf` | Pages: RunDetail, RunResults, TrialCompare, ModelCard, ForecastWorkbench and both helpers. Adds `pages/plotTitles.ts`, `pages/runs.i18n.test.tsx`, the Spanish smoke test and the RunResults plotly mock. |
| `f422dac9` | TrialDetail: every tab and dialog, tuning history, blend/stack contribution, Markdown model-card export. Adds `TrialDetail.i18n.test.tsx`. |
| `6b97a9b0` | Merges `feat/studio-v2` (the format helpers, then groups B and D). |
| `8a1ad26c` | RunResults uses `t(NO_DATE_NOTICE_KEY, { ns: 'experiments' })` after group B merged. |

## Tests

- `npm run typecheck`: clean.
- `npx eslint --max-warnings 0` on every changed file: clean.
- Group C vitest files, run in batches of 2 or 3, all pass: the 3 new no-literal files (20 + 6 tests), the existing tests for RunResults, RunResults.tasks, ModelCard, TrialDetail.tuneHistory, both helper tests, ensembles helpers, TrainingOverlay, EventStream, Leaderboard, TrialsCard, TrialActionDialog, RecommendationsPanel, FailureDebuggerCard and RunExplainerCard, plus `i18n.test.tsx`.
- Other groups' tests that render group C components also pass after the merge: algorithms, AlgorithmsStep, experiments, monitoring, productionPages, studio, tabs and workspaces.
- Each no-literal test waits for loaded content (`findBy…`) before it calls `expectNoRawLiterals`. Tabs, dialogs, the expanded error row, the predict result, the CV and cohort panels, and the tuned and blended trial variants each get their own check.

### RunResults.test.tsx

This file already failed to load before T36. I confirmed it by running the base `RunResults.tsx` against it: plotly's mapbox bundle calls `URL.createObjectURL`, which jsdom doesn't have. The test now uses `vi.mock('react-plotly.js', () => ({ default: () => null }))`, with no canvas package, and all 19 tests pass in English.

## English assertions that changed

The shared `formatDuration` output differs slightly from the old local copies:

- `runResults.helpers.test.ts`: `'2m 5s'` became `'2m 05s'`.
- `RunResults.test.tsx`: `'2m 5s'` became `'2m 05s'`.
- `EventStream.test.tsx`: `'3.5s'` became `'3.5 s'`.
- `runDetail.helpers.test.ts`: tab labels are now catalogue keys (`runDetail.tabs.*`), translated at render time.
- `ensembles.helpers.test.ts`: `softVotingBlocker` now returns the member names. The sentence is built in the catalogue so it can be pluralized in Spanish.

## Files edited outside the strict §8 list (group C helpers only)

- `components/ensembles/ensembles.helpers.ts` (+ test): this is EnsembleActions' own helper, and it returned an English sentence.
- `pages/plotTitles.ts` (new): one map of plot-kind titles shared by ModelCard and TrialDetail. It replaces two copies of the same `PLOT_TITLES` constant.

## Shared files needed but not touched

- Mocked in my tests because other groups own them: `BackButton`, `WorkerLoadCard`, `CommentsPanel`, `DeployFromPipelineDialog`, `deploy/DeployExportPanel`, `PipelineDiagram`.
- `ForecastSettings.helpers.ts` (group B): I use its `NO_DATE_NOTICE_KEY`. Its deprecated English `NO_DATE_NOTICE` export no longer has any group C users.
- `RecommendationsPanel` renders `stepCategoryStyle`'s icon (group B). It has no text, so nothing was needed there.
- `common.json`: read only (actions, states, fields). `nav.json`: read only (`items.workspaces` for breadcrumbs).

## Decisions worth a look

- **Kept as-is (data or code):** engine event kinds, which still show raw when a kind has no mapped label; hyperparameter names and `formatParam` output (`None`, `''`); `n_estimators`; metric names; plot-kind ids for unknown kinds; fold strategies; the provider and model name on the AI cards. The ✨ prefix on the AI cards stays outside `t()`, unchanged.
- **Bagging, Boosting, SHA-256 and Δ** go through `t()` with the same text in both languages, so the no-literal test stays strict.
- **The Markdown model-card export** follows the interface language. It is a document for people, not a machine format.
- **Two catalogue tags:** `col` is an HTML void element in the i18next Trans parser, so the held-out pill uses `<c>`. Other phase-B agents should avoid void-element names (`col`, `br`, `img`, `input`, `hr`) as Trans tags.

## Glossary additions (pick-ups for §7)

| English | Spanish |
|---|---|
| ensemble | ensamble |
| blend / stack | combinar / apilar (combinación / apilamiento) |
| meta-learner | metamodelo |
| soft / hard voting | votación suave / dura |
| promote / promoted | promover / promovido |
| withdraw (a promotion) | retirar |
| model card | ficha del modelo |
| forecast workbench | banco de pronósticos |
| rank (position) | puesto |
| baseline | línea base |
| request snapshot | instantánea de la solicitud |
| cohort | cohorte |
| holdout | datos de validación |
| score (value) | puntaje |
| feature importance | importancia de variables |
| residuals | residuos |
