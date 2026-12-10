# Task XD report: accessibility fixes, group D (models, deployments, monitoring)

Worktree `.worktrees/sv2-xd`, branch `feat/studio-v2-xd`, base `38ee22fa`. Not pushed or merged.
Commit: `5d0358a6` fix(web): group D accessibility (deploy, models, monitoring).

## Findings fixed

| ID | Sev | Fix |
|---|---|---|
| D1 | High | `DriftAnalysisModal` and `DeploymentReviewModal` now use the shared `Dialog` (its current props). This gives them an accessible name from the title, Escape, `aria-modal`, the backdrop and initial focus. Focus trap and focus return arrive with E1 at merge. Removed the `✨` and `✕` glyphs. Headings, values, the reasoning text and the risk flags get dark variants. Verdict tones go from 500 to `-700` in light and `-400` in dark. Risk flags are now a `<ul>`. Pending text has `role=status` and errors have `role=alert`. |
| D2 | Medium | `Monitoring.tsx` metric chart is wrapped in a `<figure>` with an `sr-only` `<figcaption>`. It reads the metric, the point count, min and max, and the latest value (new key `rules.chartSummary_one/_other`). `AnomalyScoreCard.tsx` was not touched because it belongs to group C (see below). |
| D3 | Medium | Added an inner `overflow-x-auto` wrapper to the tables in `DeploymentVersionsCard`, `DriftReportsCard`, `PredictionLogsCard` and `PredictTester`. Also wrapped `RegisteredModels.tsx` (audit C6) and `ModelLibrarySection.tsx` (audit B7), which are group-D files under the guide, plus the snapshot table in `DriftAnalysisModal`. |
| D4 | Medium | The `PredictionLogsCard` status select gets `aria-label` (`logs.statusFilterAria`). In `DeployFromPipelineDialog`, both labels get `htmlFor` with `useId`, the slug input is `aria-describedby` its hint, and the error has `role=alert`. |
| D5 | Medium | The pending batch step ring and label are now `ink-500` with dark `ink-400`. The drift tile values are `-700` in light and `-400` in dark. Every group-D status chip now goes through a new `StatusChip`, which uses `-700` text in light mode. The dark pill colours are unchanged because they already pass. |
| D6 | Medium | `BatchPredictPanel` steps now add `sr-only` "(completed)" and "(failed)" text (`batchPredict.stepDone/stepFailed`). |
| D7 | Low | In `DriftReportsCard`, the `→` is now a lucide `ArrowRight` (aria-hidden), with an `sr-only` "{{from}} to {{to}}" (`reports.windowRangeAria`). The `✨` is a lucide `Sparkles`. |

### Status chips do not rely on colour alone (controller requirement)

New `components/deploy/StatusChip.tsx`: `tone` (success, warn, danger, accent, neutral), a text label, and a default icon for the coloured tones (`CircleCheck`, `TriangleAlert`, `CircleAlert`). The icon can be overridden, and `icon={null}` hides it. Neutral and accent chips use the label alone.

Where it is used:

- Deployment status (`deploymentStatus.ts`: `statusPill` replaced by `statusTone`, used in `Deployments.tsx` and `DeploymentDetail.tsx`)
- Registered-model version status and "current"
- Batch job status
- Drift alert status (`DriftAlertsPanel`)
- Retrain decisions (`RetrainingPanel`)
- Prediction log ok/error
- The active version
- The monitoring "fired" chip (keeps `BellRing`)
- Drift severity on `DriftDashboard` (`ShieldCheck`, `TriangleAlert`, `ShieldAlert`, matching the tiles)
- `drift_status` in `DriftReportsCard` (`DRIFT_STATUS_TONE` in `driftStatus.ts`; before this it was coloured mono text)

### Extra contrast fixes in group-D files (cheap)

- `text-ink-400` used as text or on an icon button is now `text-ink-500 dark:text-ink-400`. This covers `CommentsPanel` (the lines listed in E4), `RegisteredModels`, `ModelLibrarySection`, `PredictTester`, `RetrainingPanel` and the BatchPredict remove button.
- `text-(danger|warn|success)-600` text is now `-700`. It also gets `dark:-400` where it had no dark variant. This applies across the group-D files.
- Headings without a dark variant (`PredictTester`, `DriftReportsCard`) get one. `RegisteredModelDetail`'s required `*` is `aria-hidden`.

## Not changed

- `AnomalyScoreCard.tsx` (D2): the guide §8 lists it under group C. I left it for C1's `PlotlyFigure` summary prop.
- `.pill-*`, `.hint` and `.error` in `index.css` (group E, E3 and E6). `StatusChip` overrides the light pill text locally, so group D does not depend on E6.
- Remaining `text-ink-500` with no `dark:` variant in group-D files: these are covered by E3's global rule.

## Tests

- New `src/components/deploy/groupD.a11y.test.tsx` (6 tests):
  - Both modals expose a named `dialog` with `aria-modal`, and Escape calls `onClose`.
  - No text glyphs remain.
  - The deploy dialog slug and auth fields work with `getByLabelText`, and the slug has an accessible description.
  - The log filter combobox has a name.
  - `StatusChip` renders an aria-hidden icon with its label, and none for neutral or `icon={null}`.
- `BatchPredictPanel.test.tsx`: asserts 3 "(completed)" steps after success, and "(failed)" plus 1 "(completed)" on failure.
- Updated assertions: the verdict tone classes are now `-700` (`DriftAnalysisModal.test`, `DeploymentReviewModal.test`), and the Analyze button name has no `✨` (`monitoring.i18n.test`).
- Passing runs, 2 to 3 files at a time:
  - groupD.a11y + BatchPredictPanel (20)
  - the two modal tests + DriftReportsCard (9)
  - deploy, models and monitoring i18n + `i18n.test.tsx` parity (all pass)
  - PredictTester + DriftAlertsPanel + RetrainingPanel (20)
  - CommentsPanel + tabs + productionPages (13)
- `npm run typecheck` is clean. `npx eslint --max-warnings 0` on every changed file is clean. To satisfy react-refresh, `TONE_PILL` is no longer exported.

## Files outside group D

None edited. `driftStatus.ts` is not named in §8, but only group D (monitoring ns) uses it.

## i18n keys added (en + es)

- `deploy`: `batchPredict.stepDone`, `batchPredict.stepFailed`, `logs.statusFilterAria`
- `monitoring`: `reports.windowRangeAria`, `rules.chartSummary_one`, `rules.chartSummary_other`
