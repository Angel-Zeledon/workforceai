# Task 36 phase B, group D report: models, deployments and monitoring

Worktree `sv2-t36d`, branch `feat/studio-v2-t36d`. Base 67306f45, fast-forwarded to
`feat/studio-v2` b768af7e (coordinator correction: `formatFixed`, `formatBytes`, UTC date-only).
Not pushed or merged.

## Commits

| SHA | Scope |
|---|---|
| e882cc14 | `deploy` namespace: Deployments, DeploymentDetail, DeployFromPipelineDialog, DeploymentReviewModal, DeploymentVersionsCard, PredictTester, PredictionLogsCard, `deploy/*` (BatchPredictPanel and helpers, CopyField, DeployAnywhereTab, DeployExportPanel and helpers, DownloadTab, MonitorTab, deploymentStatus) |
| 0a1da6ed | `models` namespace: RegisteredModels, RegisteredModelDetail, ModelLibrarySection, CommentsPanel |
| 552bb6d5 | `monitoring` namespace: Monitoring, DriftDashboard, DriftAnalysisModal, DriftReportsCard, `monitoring/*` (DriftAlertsPanel, RetrainingPanel, monitoring.helpers), new `components/driftStatus.ts` |

Each commit adds the `en` and `es` keys for its namespace and its no-literal test file.

## What changed

- Every user-visible string in the group goes through `useTranslation()`: text, `aria-label`,
  `title`, `placeholder`, tooltips, `window.confirm` text, thrown validation messages, and
  pending states.
- Constant maps hold catalogue keys instead of English. Examples: deployment status and auth mode
  (`deploymentStatus.ts`), batch job status, kit descriptions and steps (`KIT_TARGETS` now has
  `descriptionKey` and `stepKeys`), alert comparators, destinations and metrics, drift severity,
  drift status, retrain decisions and the frequency presets.
- These helpers now take the caller's `t`:
  - `statusLabel` / `authLabel` / `formatLatency`
  - `uploadErrorMessage` / `describeJobError`
  - `formatInterval` / `frequencyOptions` / `describeNotifications`
  - `presetOptions` (new)
  - `platformOptions(otherLabel)`, which replaces the `PLATFORM_OPTIONS` constant
- Every ★ `toLocale*` / `toFixed` that users see is replaced with the matching helper:
  - Dates: `formatDateTime` / `formatDate(…, 'date')`.
  - Counts: `formatInteger`.
  - Fixed decimals: `formatFixed`, which keeps the exact digits so existing assertions such as
    `10.0000` and `0.410` still pass.
  - Margins: `formatPercent` / `formatDecimal`.
  - File sizes: `formatBytes`. The local copy in `batchPredict.helpers.ts` is removed, along with
    its unit test.
  - `monitoring.helpers.formatDateTime` delegates to `@/i18n/format` and keeps its `-` fallback.
- The one intentional `toFixed` left is in RetrainingPanel: it seeds an editable input with a
  machine value, so it is not a display string.
- Plurals use `_one` / `_other`. One side effect: "1 predictions" now reads "1 prediction".
- `<Trans>` takes user data (pipeline names, request ids, routes, rule metrics) through
  **self-closing component tags with their own children** (`Model <link/>`), not
  `<tag>{{value}}</tag>`. I checked this: an interpolated value that contains `<b>` breaks
  `<Trans>` parsing, so interpolation is only used for values the app controls.
- Layout and behaviour are unchanged. The ✨/✕ glyphs in the two LLM modals stay as they were,
  outside `t()`.

## Tests

- New no-literal tests, all waiting for loaded content before calling `expectNoRawLiterals`:
  - `src/pages/models.i18n.test.tsx`: 7 tests.
  - `src/pages/deploy.i18n.test.tsx`: 13 tests.
  - `src/pages/monitoring.i18n.test.tsx`: 9 tests.
- Together they cover:
  - Each page in its loaded state, plus its empty state.
  - The dialogs: new model, deploy, new alert rule and retrain confirm.
  - The deployment detail tabs.
  - The batch predict states: pick, recent jobs, failed and inactive.
  - All three deploy & export tabs.
  - The analysis modal and the record form.
- Each file has a Spanish smoke test.
- I updated these existing tests:
  - `batchPredict.helpers.test.ts` and `RetrainingPanel.test.tsx`: pass `i18n.getFixedT('en', ns)`
    to the helpers that now take `t`. The English expectations are unchanged.
  - `BatchPredictPanel.test.tsx`: the "running" assertion is now a bare `findByText`. With a 10 ms
    poll, the row could be replaced by the result before the follow-up `expect` ran, which made it
    flake about 1 run in 3.
- `npm run typecheck`: clean.
- `npx eslint --max-warnings 0` on all changed files: clean.
- vitest on the group's files, `productionPages`, `tabs` and `i18n.test.tsx`: all pass.
- Full `npx vitest run`: 81 of 82 files pass and 587 of 587 tests pass.
  - The one failing file is `src/pages/RunResults.test.tsx`, which belongs to group C. It fails
    while loading: plotly.js's mapbox-gl calls `URL.createObjectURL` / canvas, which jsdom does not
    support, so no test in it runs.
  - It is not caused by this group's changes. It fails the same way on base b768af7e, which I
    checked in a temporary worktree.

## Glossary additions (EN to ES)

| English | Spanish |
|---|---|
| ingestion key | clave de ingesta |
| threshold | umbral |
| acknowledge (alert) | reconocer |
| snapshot (drift report) | resumen |
| staging (version status) | pruebas |
| breadcrumb | ruta de navegación |
| severity | gravedad |
| roll back | volver a esta versión / volver a la vN |
| baseline model | modelo de referencia (baseline) |
| slug | slug |
| kit | kit |

## Shared files needed but not touched

- `components/BackButton.tsx` (group E): its default label `'Back'` is a raw literal. My tests mock
  it.
- `components/Markdown.tsx` (group E): it renders the comment body, which is user data and allowed
  in the test.
- My tests also mock `PlotlyFigure` (group C).
