# Task 36 phase B review (67306f45..HEAD, apps/web)

Method: grep sweeps for hard-coded English (JSX text, string props, object-literal labels, ternaries, confirm/throw/document.title); a node parity script over all 15 namespaces (2,989 flattened keys); a manual read of about 350 es values across every namespace; a script listing removed logic lines in every converted .ts/.tsx file that do not reappear in the diff; a read of the largest diffs; `npm run typecheck` (clean); and `i18n.test.tsx`, `deploy.i18n.test.tsx`, `monitoring.i18n.test.tsx` (47 tests pass).

## 1. Coverage gaps (hard-coded user-visible English)

Essentially none. The greps found no untranslated user-facing copy outside tests, `src/i18n` and `legal/`. The phase-B close-out grep (`toLocale*` / `new Intl`) is empty outside `src/i18n`. Only these hits:

- `components/AddDataDialog.tsx:271` `super(detail ?? 'Connection failed')`. The message is never rendered (line 386 uses `err.detail`), so it is dead English. Minor.
- `components/deploy/BatchPredictPanel.tsx:563` (`{pct}%`) and `components/ExperimentConfigForm.tsx:80` build percentages by hand instead of `formatPercent`. Es Intl style is "50 %". Cosmetic.
- Deprecated English exports still present: `components/ForecastSettings.helpers.ts:36` `NO_DATE_NOTICE`, `connectionForm.helpers.kindLabel()`, `dataQuality.helpers.taskLabel`. Confirm nothing renders them.
- Not gaps (intentional): `TrialsCard.tsx:145` `'Accuracy'` metric fallback; `PipelineDiagram.tsx:515/599` (sklearn class names); `GitRepositories.tsx:23-26` (brands); `Notebooks.tsx:149` ("Julia 1.9"); "PyCaret Studio"; `AlgorithmsStep.helpers.ts:95/155` ('Search space' is an API group id).

Count: 0 real user-visible gaps, 3 minor items.

## 2. Spanish issues

Quality is high: natural Latin-American Spanish, informal tú throughout (no usted forms found; the "su/sus" hits are possessives of things), glossary respected, no machine-translation artefacts or gender errors in the sample. Parity: 0 missing or extra keys, 0 `{{var}}` mismatches, 0 `<tag>` mismatches. 75 `_one/_other` pairs, all differ in es (3 are "+N más", correct). 109 identical en/es values; all acceptable (brands, codes, "error", "manual", "Plan", "Clustering" per glossary, placeholders, "Webhooks").

| Key | Current | Suggested |
|---|---|---|
| settings:connectionForm.fields.dataset | Dataset | Conjunto de datos (glossary), unless it is the literal BigQuery field name |
| common:aiAdvisor.noKey | No hay clave de API: las asesorías están desactivadas. | No hay clave de API: los avisos del asesor están desactivados. |
| runs:forecastWorkbench.title | Banco de pronósticos | Mesa de trabajo de pronósticos |
| admin:auditLog.payload | Contenido (depurado) | Contenido (con datos sensibles ocultos) |
| admin:workerLoad.etaRemaining | ~{{duration}} restantes | Quedan ~{{duration}} (match runs:runningCard.remaining) |

Count: 5 actionable, all minor. Optional: `runs:trialsCard.kindFrom_one` "a partir de 1 fuente" is stiff but correct.

## 3. Behaviour regressions

None found. Checked TrialDetail, PipelineStudio, RunResults, DeploymentDetail, BatchPredictPanel (+helpers), AddDataDialog, UsagePlan (+helpers), AlgorithmsStep (+helpers), NewExperiment, PipelineManagement, Secrets, BackupRestoreCard. A script listing removed logic lines that do not reappear flagged only:

- Renames where a variable `t` collided with the translator (`node`, `next`, `tpl`, `x`) in PipelineStudio, DeploymentDetail, NewExperiment, ExperimentTemplates. Equivalent.
- `confirm()` text through `t`; conditions unchanged.
- `TASKS.some(...)` became `isKnownTask(...)`; `resolveDatasetId` takes a failure message; call sites updated.
- Format-helper swaps.

No translated string is sent to an API or compared in logic: option `value`s are literal ids, and `t()` only appears in label/title/aria/trace-name positions. Server-text sniffing in `describeJobError` is pre-existing and runs on the raw message. `t` in `useMemo`/`useEffect` deps (7 places) only feeds display data, so no refetch loops.

English output changed slightly (documented by the groups): `1.50 KB`, `25.0 MB`, `2m 05s`, `3.5 s`, singular plurals. Tests were updated for these. Edge cases in the shared helpers: `formatDuration` can print "1m 60s" when the seconds remainder rounds to 60; `formatBytes` near a unit boundary can print "1,024.0 KB". Cosmetic.

## 4. Formatting

All ★ files use `@/i18n/format`. `formatFixed` is used wherever fixed digits are needed. The three `formatDecimal` uses are legitimate (`DataQualityPanel:100`, `monitoring.helpers:116`, `RegisteredModelDetail:350`); the last drops trailing zeros for a primary metric (0.9 instead of 0.9000), so `formatFixed` would match the other metric cells. The only `toFixed` left is `RetrainingPanel.tsx:86`, a machine value for an editable input (justified).

## 5. Tests

- 15 `*.i18n.test.tsx` files. Every async-data test waits (`findBy*`) before `expectNoRawLiterals`. Tests with no wait render components with no async content, or assert a static element first. I found none that can pass on an empty or loading DOM, though `testing.tsx` still has no "at least one pseudo segment" guard.
- No existing assertion was deleted outright. Changed: the local `formatBytes` test was removed (the shared one is covered in `i18n.test.tsx` and `UsagePlan.test`); `BatchPredictPanel.test` changed `expect(await findByText)` to `await findByText` (same strength); formatter-output updates; `t` parameter plumbing. All justified.
- `data-i18n-ignore` is used 58 times, mostly column names, sample cells, server text. One over-reach: `DatasetExploreModal.tsx:817` marks a button whose label includes the translated warning kind.
- Each group has a Spanish smoke test.

## 6. Layout at 375px

Low risk. `Tabs` and the `AlgorithmList` task tabs scroll horizontally, `PageHeader` actions wrap, wide tables sit in `overflow-x-auto`. Worth a visual check in es:

- `pages/Workspaces.tsx:39` "Nuevo espacio de trabajo" on a `shrink-0` button (header wraps; fine).
- `pages/NewExperiment.tsx:509` "Elegir de los datos" (`whitespace-nowrap`) beside a `flex-1` control.
- `components/StepConfigPanel.tsx` ~line 105: 11px link "Seleccionar todas las compatibles" (33 chars) in a 252px panel.
- `pages/RunResults.tsx:297` nowrap table headers (table scrolls).

## Other issues

**Critical:** none.

**Important:** none.

**Minor:**
1. `expectNoRawLiterals` has no zero-segment guard (phase-A review Important 4 only partly addressed by per-test waits).
2. Hand-built percent strings; `formatDuration` 60 s carry; `formatBytes` boundary rounding.
3. `data-i18n-ignore` on a translated label at `DatasetExploreModal.tsx:817`.
4. Dead English fallback and deprecated English exports (section 1).
5. Spanish wording items (section 2).
6. Both languages are statically imported (about 3k keys); revisit if the main chunk grows.

## Assessment

**Approved.** Typecheck is clean, parity is exact, coverage is effectively complete, no behaviour change found, and the tests wait for content. Nothing blocks merging; the list below is optional polish and does not need parallel fan-out.

Optional polish by owner:
- common / admin (E): `aiAdvisor.noKey`, `auditLog.payload`, `workerLoad.etaRemaining` wording.
- settings (E): `connectionForm.fields.dataset`.
- runs (C): `forecastWorkbench.title`.
- experiments (B) and deploy (D): use `formatPercent` at `ExperimentConfigForm.tsx:80` and `BatchPredictPanel.tsx:563`; use `formatFixed` at `RegisteredModelDetail.tsx:350`.
- data (A): drop `data-i18n-ignore` at `DatasetExploreModal.tsx:817`.
- shared: fix the `formatDuration` 60 s carry; add a zero-segment guard to `expectNoRawLiterals`.
