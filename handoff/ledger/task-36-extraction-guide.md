# Task 36 — String extraction guide (phase B)

Phase A (branch `feat/studio-v2-t36`, commits `51e5893f`, `de17b962`, `b5aeeb36`)
added the i18n infrastructure and converted the app shell. Phase B converts
every other screen, one page group per agent. Follow this guide exactly so
five agents can work in parallel without merge conflicts.

Reference conversions to copy from:

- `apps/web/src/pages/AccountSettings.tsx`: cards, constant arrays, dialogs,
  `common` reuse.
- `apps/web/src/pages/Signup.tsx`: `<Trans>` with links, interpolation.
- `apps/web/src/components/Layout.tsx`: `t` passed into a non-component
  builder (`buildNavGroups`).
- Tests: `apps/web/src/pages/shell.i18n.test.tsx` and
  `apps/web/src/components/Layout.i18n.test.tsx`.

## 1. What exists

| File | Purpose |
|---|---|
| `src/i18n/index.ts` | Initialises i18next synchronously. Exports `i18n`, `setLanguage`, `currentLanguage`, `SUPPORTED_LANGUAGES`. |
| `src/i18n/resources.ts` | Registers **all** namespaces. Do not edit it in phase B. |
| `src/i18n/locales/{en,es}/<ns>.json` | Catalogues. Files for your namespaces already exist as `{}`. |
| `src/i18n/i18next.d.ts` | Typed keys: `t('typo')` fails `tsc`. |
| `src/i18n/format.ts` | `formatDate`, `formatDateTime`, `formatRelativeTime`, `formatNumber`, `formatInteger`, `formatDecimal`, `formatPercent`, `formatCompact`, `EMPTY_VALUE`. |
| `src/i18n/testing.tsx` | `renderPseudo`, `expectNoRawLiterals`, `findRawLiterals`, `pseudo()`. |
| `src/i18n/i18n.test.tsx` | Checks that `es` mirrors `en` key for key, with the same `{{vars}}` and `<tags>`. |
| `src/i18n/testSetup.ts` | Vitest setup: every test starts in English, so existing English assertions keep passing. |

## 2. Namespaces and ownership

Only edit the JSON files of your own group. **`common.json` belongs to
group E.** Other groups only read it. If you need a shared word that
`common` lacks, put it in your own namespace. Duplicates across
namespaces are fine.

| Namespace | Owner | Use for |
|---|---|---|
| `common` | E (read-only for A to D) | `actions.*` (Save, Cancel, Delete, Retry...), `states.*` (Loading…, Saved., None...), `fields.*` (Name, Status, Created...), `theme`, `language`, `legal`, `dialog`, `pagination`, `slider` |
| `nav`, `auth`, `account` | done in phase A | Do not edit. |
| `workspaces`, `data` | A | |
| `studio`, `experiments` | B | |
| `runs` | C | |
| `models`, `deploy`, `monitoring` | D | |
| `automation`, `settings`, `admin` | E | |

## 3. Key naming

- Nested objects: `<screen or component>.<element>`, camelCase, e.g.
  `datasets.uploadButton`, `profile.missingValues`, `drift.alertTitle`.
  Use one top-level object per page or major component, named after it in
  camelCase (`dataProfile`, `batchPredict`).
- Name keys by role, not by English text: `deleteConfirmTitle`, not
  `areYouSure`.
- Suffixes: `...Title`, `...Body`, `...Hint`, `...Label` (form labels),
  `...Placeholder`, `...Aria` (aria-only text), `...Empty` (empty state),
  `...Error`, `submit` / `submitting` for button idle and pending text.
- Plurals: i18next suffixes. `"rows_one": "{{count}} row"`,
  `"rows_other": "{{count}} rows"`, called as `t('x.rows', { count })`. Spanish
  uses the same `_one` / `_other`. Never build plurals with `count === 1 ? ...`.
- Interpolation: `{{name}}`. Never concatenate translated fragments
  (`t('a') + name + t('b')`), because word order differs in Spanish. One
  sentence = one key.
- Do not use `.`, `:` or spaces inside a key segment. `.` nests and `:`
  selects the namespace.

## 4. Converting a component

```tsx
import { useTranslation } from 'react-i18next';

export function Datasets() {
  const { t } = useTranslation('data');            // your namespace
  ...
  <h1>{t('datasets.title')}</h1>
  <Button>{t('actions.save', { ns: 'common' })}</Button>
  <input placeholder={t('datasets.searchPlaceholder')} aria-label={t('datasets.searchAria')} />
  <p>{t('datasets.rows', { count: ds.n_rows })}</p>  // plural
```

Rules:

1. **Every user-visible string goes through `t`**: text, `aria-label`,
   `title`, `placeholder`, `alt`, toast and confirm messages, document
   titles, button pending states, and empty states.
2. **Always use the `useTranslation()` hook's `t`.** Do not import `i18n` and
   call `i18n.t` in components. That text skips the pseudo-locale and fails
   the no-literal test.
3. **Constants outside components** (option lists, column definitions,
   status maps) store **keys**, not English. Translate them at render time:

   ```ts
   const ROWS = [
     { key: 'run_failed', label: 'notifications.runFailed' },
   ] as const satisfies readonly { key: string; label: string }[];
   ...
   {t(row.label)}
   ```

   Or pass `t` into a builder function, typed as `TFunction<'data'>` (see
   `buildNavGroups` in `Layout.tsx`).
4. **Helpers (`*.helpers.ts`) that return display text**: either return a
   key plus params (`{ key: 'runs.duration.minutes', params: { m } }`), or
   take `t: TFunction<'runs'>` as an argument. Keep them pure so their unit
   tests stay simple.
5. **Sentences with links or markup** use `<Trans>`. Use named tags in the
   catalogue and pass `components`:

   ```json
   "agree": "I agree to the <terms>Terms of Use</terms> and <privacy>Privacy Policy</privacy>."
   ```

   ```tsx
   <Trans t={t} i18nKey="signup.agree" components={{ terms: <Link to="/legal/terms" />, privacy: <Link to="/legal/privacy" /> }} />
   ```

6. **Dynamic enum values from the API** (statuses, task types) map through a
   key object, so the keys stay typed:

   ```ts
   const STATUS_KEY = { running: 'status.running', failed: 'status.failed' } as const;
   t(STATUS_KEY[s] ?? 'status.unknown')
   ```

   Template-literal keys such as ``t(`status.${s}`)`` only type-check when `s`
   is a union of known values. Fall back to `{ defaultValue: s }` when the
   API can return values you do not know.
7. **Do NOT translate** (engine-of-the-UI principle, `apps/web/CLAUDE.md`):
   model names, hyperparameter names or descriptions, metric names (AUC, F1,
   R2...), step names or descriptions from the step catalogue, column names,
   anything returned by `describe_*` or `list_*`, error text from the server
   (`errorMessage(err)`), user data, code snippets, and file formats (CSV,
   Parquet). Static UI labels **about** them are translated.
8. **Dates and numbers**: replace every `toLocaleString()`,
   `toLocaleDateString()`, `toFixed()` shown to users, and `new Intl.*`
   with `src/i18n/format.ts`. Use `formatDateTime(iso)`,
   `formatRelativeTime(iso)`, `formatInteger(n)`, `formatDecimal(metric, 4)`
   and `formatPercent(fraction)`. Pass numbers into `t()` already formatted:
   `t('x.total', { total: formatInteger(n) })`. Plural forms still take the
   raw number in `count`. Files with ad-hoc formatting are listed per group in
   section 8. Keep machine formats (CSV export, ISO in URLs) as they are.
9. Brand names `PyCaret` / `PyCaret Studio` stay literal (the harness
   allows them). Keyboard hints such as `⌘K` stay literal; allow them in
   the test.
10. Add the `es` translation **in the same commit** as the `en` key. The
    parity test fails otherwise.

## 5. Adding the no-literal test for a page

One test per screen and per important state (empty, loaded, dialog open,
error). Put the tests in `<Page>.i18n.test.tsx` next to the page, or in a
group file such as `src/pages/data.i18n.test.tsx`. Reuse the page's
existing test mocks.

```tsx
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

it('datasets page renders no raw literals', async () => {
  renderPseudo(<Datasets />, { wrapper: Providers });          // same providers/mocks as the existing test
  await screen.findByText(pseudo('Upload data'));             // pseudo('<English text>') matches the rendered string
  await userEvent.click(screen.getByRole('button', { name: pseudo('Upload data') }));  // open dialogs/menus
  expectNoRawLiterals(document.body, {
    allow: ['iris.csv', 'Ann Lee', /^\d{4}-\d{2}-\d{2}$/],   // API data shown verbatim; whole-segment match
  });
});
```

- Under `renderPseudo`, each catalogue string renders as `⟦English⟧`.
  Anything else with letters fails, and the error lists the offending
  strings.
- `allow` holds **data only** (names, filenames, emails, ids, metric names
  from the API). A string must equal a whole text segment; a RegExp must
  match the whole segment. Never allow UI copy.
- Mark a subtree that is pure data (a code block, user Markdown, a table of
  raw dataset cells) with `data-i18n-ignore` instead of listing every cell.
- Mock child components owned by another group (`vi.mock('@/components/X',
  () => ({ X: () => null }))`) so a test covers only your own strings, as
  `Layout.i18n.test.tsx` does for `CommandPalette`.
- Existing English tests keep passing unchanged, because tests run in `en`.
  Update an assertion only when you change the English copy. Prefer not to
  change it.
- Add one Spanish smoke assertion per group: switch with
  `await act(() => setLanguage('es'))`, then assert one translated heading.
  See the `Spanish` block in `shell.i18n.test.tsx`.

## 6. Per-agent checklist

1. Branch from the latest `feat/studio-v2` after phase A merges. Run
   `cd apps/web && npm ci`.
2. For each file in your group: add keys to `en/<ns>.json` and
   `es/<ns>.json`, convert the file, and replace ad-hoc date/number
   formatting.
3. Add the no-literal tests (section 5).
4. Verify. Run your test files 2 to 3 at a time, plus
   `npx vitest run src/i18n/i18n.test.tsx`. Then run
   `npx tsc -p tsconfig.app.json --noEmit` and
   `npx eslint --max-warnings 0 <your files>`.
5. Grep your group's files for leftovers:
   `grep -nE ">[^<{}]*[A-Za-z]{2,}[^<{}]*<|(aria-label|title|placeholder)=\"[A-Za-z]" <files>`.
   Check every hit.
6. Commit with the attribution lines. Add a release-notes line under the
   Studio v2 session if the plan asks for one.

## 7. Glossary EN to ES (Latin-American Spanish, informal "tú")

Use these terms everywhere. If a term is missing, add it here in your report
and pick the plainest common term.

| English | Spanish |
|---|---|
| workspace | espacio de trabajo |
| project | proyecto |
| dataset | conjunto de datos |
| data source | fuente de datos |
| column / feature | columna / variable |
| target | variable objetivo |
| experiment | experimento |
| run | ejecución |
| trial | prueba |
| leaderboard | ranking |
| model | modelo |
| model registry | registro de modelos |
| pipeline | pipeline (m.) |
| step (pipeline) | paso |
| train / training | entrenar / entrenamiento |
| tune / tuning | ajustar / ajuste |
| hyperparameter | hiperparámetro |
| cross-validation / fold | validación cruzada / partición (fold) |
| metric | métrica (AUC, F1, R2, RMSE stay as is) |
| prediction / predict | predicción / predecir |
| batch prediction | predicción por lotes |
| deployment / deploy | despliegue / desplegar |
| endpoint | endpoint |
| monitoring | monitoreo |
| drift | deriva |
| alert | alerta |
| retraining | reentrenamiento |
| schedule | programación |
| template | plantilla |
| use case | caso de uso |
| webhook | webhook |
| approval | aprobación |
| lineage | linaje |
| connection | conexión |
| secret | secreto |
| API key | clave de API |
| member / role | miembro / rol |
| settings | configuración |
| dashboard | panel |
| upload / download | subir / descargar |
| sign in / sign out / sign up | iniciar sesión / cerrar sesión / registrarse |
| queue / worker | cola / worker |
| time series / forecast | serie temporal / pronóstico |
| anomaly detection | detección de anomalías |
| clustering | clustering (agrupamiento in prose) |
| classification / regression | clasificación / regresión |
| notebook | notebook |
| audit log | registro de auditoría |

Style: concise, sentence case. Use "tú" ("Elige", "Sube", "Tu cuenta").
Buttons take the infinitive ("Guardar", "Crear ejecución"). Use
`…` (one character) for loading text, as in `common.states.loading`.

## 8. Phase-B groups

Line counts are from the phase-A base. The phase-A shell, `Dialog`,
`ui/Pagination` and `ui/Slider` are already done. **★** marks a file with
ad-hoc `toLocale*` / `Intl` / `toFixed` formatting to replace.

### A. Workspaces, projects and data (ns `workspaces`, `data`), about 7.4k lines

- `src/pages/Workspaces.tsx`★, `WorkspaceDetail.tsx`★, `WorkspaceHome.tsx`,
  `ProjectDetail.tsx`★, `UseCaseTemplates.tsx`, `Notebooks.tsx`★,
  `Analyses.tsx`★, `AllDatasets.tsx`, `Datasets.tsx`★, `DataProfile.tsx`★
- `src/components/AddDataDialog.tsx`★ (+`addData.helpers.ts`),
  `DataSourcesSection.tsx`★, `DatasetExploreModal.tsx`★,
  `DataQualityPanel.tsx`★ (+`dataQuality.helpers.ts`),
  `ColumnPickerModal.tsx`★, `SampleDatasetsBrowserModal.tsx`★,
  `AnalyzeDatasetModal.tsx`, `GetStartedChecklist.tsx`,
  `ProjectMembersSection.tsx`

### B. Pipeline Studio and experiment setup (ns `studio`, `experiments`), about 8.2k lines

- `src/pages/PipelineStudio.tsx`, `PipelineStudioList.tsx`★,
  `NewExperiment.tsx`★, `ExperimentDetail.tsx`★
- `src/components/PipelineStudioCanvas.tsx`★,
  `PipelineStudioRunStatus.tsx`, `PipelineDiagram.tsx`,
  `PipelineStepBlock.tsx`, `PipelineAssistantPanel.tsx`
  (+`PipelineAssistant.helpers.ts`), `PipelineStudio.helpers.ts`,
  `StepCatalogPanel.tsx`, `StepConfigPanel.tsx`, `StepParamInput.tsx`,
  `stepCategoryStyle.tsx`, `PipelineManagement.tsx`,
  `ExperimentConfigForm.tsx`★, `ExperimentDesignerModal.tsx`,
  `ExperimentTrialsCard.tsx`, `DynamicForm.tsx` (+helpers),
  `ParameterField.tsx`, `AlgorithmCard.tsx`, `AlgorithmList.tsx`,
  `AlgorithmTuning.tsx`, `AlgorithmsStep.tsx` (+helpers), `Stepper.tsx`
- From T29 (already on `feat/studio-v2`): `ForecastSettings.tsx`
  (+helpers). If T28 has merged by then, its Studio files also belong here.

### C. Runs and results (ns `runs`), about 8.2k lines (TrialDetail alone is 2.6k)

- `src/pages/RunDetail.tsx`, `RunResults.tsx`★, `TrialDetail.tsx`★,
  `TrialCompare.tsx`, `ModelCard.tsx`, `ForecastWorkbench.tsx`,
  `runDetail.helpers.ts`, `runResults.helpers.ts` (`formatDuration`,
  `formatBytes`)
- `src/components/TrialsCard.tsx`, `TrialActionDialog.tsx`,
  `Leaderboard.tsx`, `TrainingChart.tsx`, `TrainingChip.tsx`,
  `TrainingOverlay.tsx`, `RunRunningCard.tsx`, `RunExplainerCard.tsx`,
  `FailureDebuggerCard.tsx`, `EventStream.tsx`★, `EventLogDrawer.tsx`★,
  `ensembles/EnsembleActions.tsx`, `RecommendationsPanel.tsx`,
  `PlotlyFigure.tsx`
- From T29: `AnomalyScoreCard.tsx`.

### D. Models, deployments and monitoring (ns `models`, `deploy`, `monitoring`), about 6.5k lines

- `src/pages/RegisteredModels.tsx`★, `RegisteredModelDetail.tsx`★,
  `Deployments.tsx`★, `DeploymentDetail.tsx`★, `Monitoring.tsx`★,
  `DriftDashboard.tsx`★
- `src/components/ModelLibrarySection.tsx`, `DeployFromPipelineDialog.tsx`,
  `DeploymentReviewModal.tsx`, `DeploymentVersionsCard.tsx`★,
  `PredictTester.tsx`, `PredictionLogsCard.tsx`★,
  `deploy/BatchPredictPanel.tsx`★ (+`batchPredict.helpers.ts`),
  `deploy/CopyField.tsx`, `deploy/DeployAnywhereTab.tsx`,
  `deploy/DeployExportPanel.tsx` (+helpers), `deploy/DownloadTab.tsx`,
  `deploy/MonitorTab.tsx`, `deploy/deploymentStatus.ts`,
  `DriftAnalysisModal.tsx`★, `DriftReportsCard.tsx`★,
  `monitoring/DriftAlertsPanel.tsx`, `monitoring/RetrainingPanel.tsx`,
  `monitoring/monitoring.helpers.ts`★ (has its own `formatDateTime`:
  delegate it to `@/i18n/format`), `CommentsPanel.tsx`★
  (+`comments.helpers.ts`)

### E. Automation, settings, admin and shared UI (ns `automation`, `settings`, `admin`; owns `common`), about 6.5k lines

- `src/pages/Schedules.tsx`★, `ExperimentTemplates.tsx`, `Webhooks.tsx`★,
  `Approvals.tsx`, `Lineage.tsx`★, `GitRepositories.tsx`★,
  `Connections.tsx`★, `Secrets.tsx`★, `LLMSettings.tsx`,
  `AdminIntegrations.tsx`, `AdminWorkspace.tsx`, `WorkspaceMembers.tsx`★,
  `ApiKeysScreen.tsx`★, `AdminUsers.tsx`★, `AuditLogViewer.tsx`★,
  `QueueAdmin.tsx`
- `src/components/ConnectionForm.tsx` (+helpers), `BackupRestoreCard.tsx`,
  `WorkerLoadCard.tsx`, `CommandPalette.tsx` (reuse `nav:items.*` for
  destinations), `AIAdvisorWidget.tsx`★, `BackButton.tsx`, `InfoIcon.tsx`,
  `Markdown.tsx`, `ui/EmptyState.tsx`, `ui/InfoTooltip.tsx`, `ui/Tabs.tsx`
  and the rest of `ui/*`
- Phase B close-out, after A to D merge (whoever finishes last, or E): run
  `grep -rnE "toLocale(String|DateString|TimeString)\(|new Intl\." apps/web/src --include=*.tsx --include=*.ts | grep -v src/i18n`.
  The result should be empty. Also skim `App.tsx` routes for any screen
  without a no-literal test.

## 9. Known limits

- The language is per browser (localStorage `pycaret-lang`). The API has no
  user preference field yet, and server-sent emails and server error
  messages stay English.
- Legal pages (`src/legal/Terms|Privacy|Cookies.tsx`) stay English by
  design. Do not translate their bodies.
