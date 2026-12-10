# Accessibility and responsive-layout audit - Studio v2

Branch `feat/studio-v2`, HEAD 38ee22fa, `apps/web`. Read-only static audit (no browser run, no edits). Paths are relative to `apps/web/src`. WCAG 2.2 AA unless noted.

## Method and contrast table

Ratios computed from `tailwind.config.js` (ink = zinc) and `index.css`. Body text needs 4.5:1, large text and UI components 3:1.

| Foreground / background | Ratio | Verdict |
|---|---|---|
| ink-400 `#a1a1aa` on white | 2.56 | fail |
| ink-400 on canvas `#f7f7f8` | 2.39 | fail |
| ink-400 on ink-100 | 2.33 | fail |
| ink-500 `#71717a` on white | 4.83 | pass |
| ink-500 on canvas | 4.51 | pass (barely) |
| ink-500 on ink-100 | 4.40 | fail |
| ink-500 on ink-900 (dark card) | 3.67 | fail |
| ink-500 on ink-950 (dark page) | 4.12 | fail |
| ink-500 on ink-800 | 3.08 | fail |
| ink-400 on ink-900 | 6.91 | pass (the `dark:text-ink-400` pairing is fine) |
| ink-600 on ink-900 | 2.29 | fail (never use) |
| accent-600 text on ink-900 | 3.43 | fail for small text (use accent-400, 6.97) |
| white on accent-600 (primary button) | 5.17 | pass |
| success-600 / warn-600 / danger-500 text on white | 3.77 / 3.19 / 3.76 | fail |
| pill-success / pill-warn / pill-danger light (600 on 50) | 3.58 / 3.07 / 4.41 | fail |
| dark pills (500 on ink-900) | 6.98 / 8.25 / 4.71 | pass |
| `text-red-600` on ink-900 | 3.67 | fail (hard-coded, no dark variant) |
| `#0F172A` on ink-900 (PlotlyFigure title in dark) | 1.01 | invisible |
| `#64748B` on ink-900 | 3.72 | fail |
| `#94A3B8` on white (CommandPalette hints, plot empty state) | 2.56 | fail |
| ink-200 border on white | 1.27 | decorative only |
| ink-300 border / icon on white | 1.48 | fail if it is the only cue (1.4.11) |

Counts: 105 `text-ink-400` text usages across 65 files; 628 of 647 `text-ink-500` usages have no `dark:` override.

## Verified OK (no action)

- `<html lang>` follows the language switch: `i18n/index.ts:49-52` sets `documentElement.lang` on `languageChanged`. Only the pre-hydration `index.html` default is static `en`.
- Every page has one `h1` via `PageHeader` or an explicit `h1` (auth pages with several `h1` are mutually exclusive branches).
- `InfoTooltip` (the "?" in Algorithms and ParameterField) is keyboard reachable: opens on focus, Escape closes without closing a parent dialog, tap toggles, `aria-describedby`, portal flips and clamps to the viewport (`components/ui/InfoTooltip.tsx`).
- `Tabs` implements roving tabindex, arrow/Home/End, and scrolls horizontally (`overflow-x-auto`, `shrink-0`), so long Spanish tab labels do not break 375px.
- `SegmentedControl` is a proper radiogroup with arrow keys. The mobile nav drawer (`Layout.tsx:857-930`) traps Tab, handles Escape and restores focus. The Studio config drawer (`pages/PipelineStudio.tsx:402-425`) handles Escape and focus.
- Studio step reordering has move up/down buttons in addition to drag (`PipelineStudioCanvas.tsx:133-134`), and the catalog has an "add step" button next to drag.
- Drift dashboard severity uses icon + text label + colour (`pages/DriftDashboard.tsx:133-136`), with a card list for narrow screens. Deployment and drift pills carry text labels.
- Add-data and batch-predict drop zones use a real file input (`sr-only`) with `aria-label` and progress-bar roles. Account settings and Usage have proper labels, `role=alert/status`, `role=meter`.
- A script scan found no icon-only `<button>` without a name (the `x` glyph buttons do have `aria-label`).

---

## Group A - Workspaces and data

| ID | Sev | Where | WCAG | Finding and fix |
|---|---|---|---|---|
| A1 | High | `components/AnalyzeDatasetModal.tsx:60-95` | 2.1.2, 2.4.3, 4.1.2 | Bespoke modal: `role=dialog` with no accessible name, no Escape, no focus move/trap/return, `bg-white/80` overlay, text glyph close. Replace with `components/Dialog` (after fixing E1) and lucide `X`. |
| A2 | High | `pages/Analyses.tsx:183-199` (list) | 2.1.1, 4.1.2 | `<tr onClick>` is the only way to open an analysis: no link or button, not focusable. Render the name as a `<button>`/`Link` that calls `onOpen`; keep row click as an extra. Mark the arrow glyph `aria-hidden` (or use lucide). |
| A3 | Medium | `components/DatasetExploreModal.tsx:557-562` | 2.1.1 | Warning `<li onClick>` jumps to a column, mouse only. Make the item a `<button>`. Also `:639` uses a `x` glyph as text. |
| A4 | Medium | `ColumnPickerModal.tsx:132`, `DatasetExploreModal.tsx:386`, `SampleDatasetsBrowserModal.tsx:187` | 1.3.1, 3.3.2, 4.1.2 | Search/filter inputs rely on placeholder only (placeholder is ink-400, 2.56:1). Add `aria-label` using the existing placeholder key. |
| A5 | Medium | `pages/DataProfile.tsx:758,806` (raw `<Plot>`), `DatasetExploreModal.tsx:675` (correlation heatmap `<svg>`) | 1.1.1 | Charts have no text alternative. Wrap in `role="img"` + `aria-label` summary (title, n, range); give the heatmap `<title>`/`<desc>` or an adjacent table. |
| A6 | Medium | `pages/Analyses.tsx:172,579`, `pages/Notebooks.tsx:97`; verify `Connections.tsx:248`, `Lineage.tsx:291` | 1.4.10 | `<table>` inside `card overflow-hidden p-0` with no `overflow-x-auto`: at 375px columns are clipped, not scrollable. Wrap each table in `<div className="overflow-x-auto">` inside the card. |
| A7 | Medium | `ColumnPickerModal.tsx:226,242,305`, `DatasetExploreModal.tsx:265,284,1001,1097`, `AIAdvisorWidget.tsx:200`, `DataQualityPanel.tsx:407`, `ModelLibrarySection.tsx:133` | 1.4.3, 1.4.11 | `text-ink-400` as text or icon (2.56:1, 10px at `:284` and `:1097`). Use `text-ink-500 dark:text-ink-400`. |
| A8 | Low | `pages/Workspaces.tsx:82`, `ProjectDetail.tsx:172`, `DataProfile.tsx:313`, `Connections.tsx:79`, `Notebooks.tsx:82`, `Lineage.tsx:196` | 1.3.1 | `h1` jumps to `h3` (no `h2`). Use `h2` (styling stays via class). |
| A9 | Low | `components/GetStartedChecklist.tsx:153`, `pages/ProjectDetail.tsx:321` | 1.4.11, 1.1.1 | Pending step ring/icon `border-ink-300 text-ink-400` (1.48:1 / 2.56:1). The `✓ {n}` glyph is read as "check mark". Use an ink-500 border and lucide `Check` plus `sr-only` "succeeded". |
| A10 | Low | `pages/WorkspaceDetail.tsx:233,345` | 1.4.3, 3.3.2 | Hint and required `*` use `text-ink-400 dark:text-ink-500` (2.56 / 3.67). `*` needs `aria-hidden` plus `required` on the input. |

## Group B - Studio

| ID | Sev | Where | WCAG | Finding and fix |
|---|---|---|---|---|
| B1 | High | `components/ExperimentDesignerModal.tsx:60-90` | 2.1.2, 2.4.3, 4.1.2 | Same bespoke-modal defects as A1 (no Escape, focus, name; glyph close). Migrate to `Dialog`. |
| B2 | High | `AlgorithmList.tsx:61` (11px headings), `AlgorithmTuning.tsx:204`, `ParameterField.tsx:148,154`, `PipelineStepBlock.tsx:210-211` (step action icons), `PipelineAssistantPanel.tsx:81,157-159,249,270,308` (10px mono), `PipelineDiagram.tsx:126,671` (chip `text-ink-500 dark:text-ink-500`) | 1.4.3, 1.4.11 | Primary Studio text and controls at 2.56:1 (light) or 3.67:1 (dark). Param descriptions and the tuning disabled reason are meaningful copy. Switch to ink-500/600 (light) and ink-400 (dark); action icons need 3:1 minimum. |
| B3 | Medium | `PipelineStepBlock.tsx:72-77` (buttons at `:199`) | 4.1.2 (nested-interactive) | Card is `role="button" tabIndex=0` and contains real `<button>`s (up/down/remove). `aria-label={name}` also hides the description and param count from AT. Make the container an `<li>`/`article`, put selection on one inner button, keep actions as siblings, expose the description via `aria-describedby`. |
| B4 | Medium | `AlgorithmTuning.tsx:124-137` plus es `algorithms.tuning.*` | 1.4.10 | 4-option SegmentedControl ("Ninguno / Búsqueda aleatoria / Búsqueda en cuadrícula / Bayesiana", about 60 chars at `text-xs`) in a roughly 310px card at 375px; buttons are `flex-1` without wrap or scroll. Allow `flex-wrap` or `grid grid-cols-2` below `sm`, or shorten es labels to "Aleatoria / Cuadrícula". |
| B5 | Medium | `ExperimentConfigForm.tsx:249` (label without control), `:312` (range), `:627`, `:719`; `StepConfigPanel.tsx:176`; `StepParamInput.tsx:278`; `pages/NewExperiment.tsx:343` (label is a `<span>`); `ModelLibrarySection.tsx:69` (task select) | 1.3.1, 3.3.2, 4.1.2 | Controls with no programmatic label (several `<label>` lack `htmlFor`). Add `htmlFor`/`id` or `aria-label`. |
| B6 | Medium | `Stepper.tsx:25-62` | 1.4.3, 1.3.1 | Upcoming steps are `text-ink-400` (2.56:1). Done state is an `aria-hidden` check; AT only gets `aria-current` for the active step. Add `sr-only` "(completed)" and raise colour to ink-500. |
| B7 | Medium | `pages/ExperimentTemplates.tsx:80`, `ModelLibrarySection.tsx:98` | 1.4.10 | Tables clipped in an `overflow-hidden` card at 375px. Add an `overflow-x-auto` wrapper. |
| B8 | Low | `components/ui/InfoTooltip.tsx` (`h-4 w-4`), `InfoIcon.tsx` (`h-3.5 w-3.5`, mouse-only handlers, `pointer-events-none` popover) | 2.5.8, 1.4.13 | The "?" is reachable by keyboard but its hit area is 16px (14px for InfoIcon). Keep the glyph, add `p-1 -m-1` (or `min-h-6 min-w-6`) to the button. |
| B9 | Low | `AlgorithmTuning.tsx:130-137` | 1.3.1, 4.1.2 | Disabled options carry the reason only in `title`, which disabled buttons never expose to keyboard/touch. A visible `disabledReason` span exists (`:204`); show `bayesianUnavailable` there too. |
| B10 | Low | `pages/PipelineStudioList.tsx:143` | 1.3.1 | `h1` to `h3` jump. |

## Group C - Runs, trials, results

| ID | Sev | Where | WCAG | Finding and fix |
|---|---|---|---|---|
| C1 | High | `PlotlyFigure.tsx:111-190` (used in `TrialDetail.tsx:1229`, `TrialCompare.tsx:351`, `ModelCard.tsx:90`, `ForecastWorkbench.tsx:81-125`, `Analyses.tsx:658`), raw `<Plot>` in `TrainingChart.tsx:267`, `TrialsCard.tsx:682`, `TrialDetail.tsx:2301,2492` | 1.1.1 | No chart has a text alternative or data summary. Add an optional `summary` prop to `PlotlyFigure` rendered as `role="img" aria-label` (or `aria-describedby` to an `sr-only` paragraph) generated from the figure data (title, series count, best/last value). Give raw `<Plot>` users the same wrapper. |
| C2 | High | `PlotlyFigure.tsx:115,120,145,179` | 1.4.3 | Hard-coded light-theme inline colours: title `#0F172A` on the dark `.card` (1.01:1, invisible), caption `#64748B` (3.72:1 dark), error `#7f1d1d` (1.77:1 dark), empty state `#94A3B8` (2.56:1 light). Use classes (`text-ink-900 dark:text-ink-50`, `text-ink-500 dark:text-ink-400`, `text-danger-700 dark:text-danger-300`). |
| C3 | High | `RunExplainerCard.tsx:37,62,85`, `FailureDebuggerCard.tsx:33` (also `AIAdvisorWidget.tsx` x2, `EventStream.tsx` x1) | 1.4.3 | `text-ink-900` with no `dark:` variant overrides the global heading rule, so headings and values are near-invisible (about 1.1:1) on the dark card. Add `dark:text-ink-50`; replace the sparkle glyph with lucide `Sparkles aria-hidden`. |
| C4 | High | `EventLogDrawer.tsx:234-245,327-336` | 2.4.3, 2.1.2 | Drawer is `role=dialog aria-modal` with Escape, but focus is not moved in, not trapped, and not returned to the opener. Reuse the trap/restore logic from `Layout.tsx:857-890`. |
| C5 | Medium | `TrialActionDialog.tsx:96,112,192,212,456,568`; `pages/TrialDetail.tsx:608,620` (labels without `htmlFor`), `:1491,1827` (placeholder-only or unlabeled textareas) | 1.3.1, 3.3.2 | Add `id`/`htmlFor` pairs (`useId`) and an `aria-label` on notes and raw-YAML textareas. |
| C6 | Medium | `ExperimentTrialsCard.tsx:201`, `pages/ExperimentDetail.tsx:343`, `RegisteredModels.tsx:79`; verify `TrialDetail.tsx:855,1015,1052` | 1.4.10 | Tables in `overflow-hidden` cards without horizontal scroll. Add `overflow-x-auto`. (`RunResults.tsx:458` already does it right.) |
| C7 | Medium | `ExperimentTrialsCard.tsx:153,243`, `EventStream.tsx:213,225`, `EventLogDrawer.tsx:438,442` (10px) | 1.4.3 | Timestamps, counts and empty values at `text-ink-400` 2.56:1, some at 10px. Use ink-500 / dark ink-400. |
| C8 | Low | `TrialsCard.tsx:485-490` | 1.3.1, 4.1.2 | `<tr role="link" tabIndex=0>`: keyboard works but removes row semantics for AT. Keep the Link in the name cell (`:605`) as the focus target and drop `role` on `tr`. |
| C9 | Low | `pages/TrialDetail.tsx:786` | 1.3.1 | `h1` to `h3` jump. |
| C10 | Low | `RunRunningCard.tsx:139-143` | 2.2.2 | Infinite `animate-ping` / stripe animation without `motion-reduce`. Add `motion-reduce:animate-none`. |

## Group D - Deploy and monitoring

| ID | Sev | Where | WCAG | Finding and fix |
|---|---|---|---|---|
| D1 | High | `DriftAnalysisModal.tsx:63-96`, `DeploymentReviewModal.tsx:63-90` | 2.1.2, 2.4.3, 4.1.2, 1.4.3 | Bespoke modals: no Escape, no name, no focus management, glyph close and sparkle, `bg-white/80` overlay, and `text-ink-900` headings/values without dark variants (DriftAnalysisModal x5). Migrate to `Dialog`. |
| D2 | Medium | `pages/Monitoring.tsx:355`, `AnomalyScoreCard.tsx:89` | 1.1.1 | Plotly charts without a summary; same fix as C1. |
| D3 | Medium | `DeploymentVersionsCard.tsx:67`, `DriftReportsCard.tsx:239` (6 cols), `PredictionLogsCard.tsx:74` (7 cols), `PredictTester.tsx:189` | 1.4.10 | Tables in `overflow-hidden` cards, no scroll. (`pages/Deployments.tsx` is fine.) Add `overflow-x-auto`. |
| D4 | Medium | `PredictionLogsCard.tsx:43` (status select has no label); `DeployFromPipelineDialog.tsx:90-120` (two `<label>` without `htmlFor`) | 1.3.1, 4.1.2 | Add `aria-label` / `htmlFor`. |
| D5 | Medium | `BatchPredictPanel.tsx:324,342,444`, `deploy/deploymentStatus.ts` (`pill-success`/`pill-warn`), `pages/DriftDashboard.tsx:135-136` | 1.4.3, 1.4.11 | Pending step label and ring ink-400 (2.56:1). Light pills 3.58 / 3.07:1. Tile values `text-warn-600` / `text-success-600` on white (3.19 / 3.77:1) at 18px semibold (not "large"). Use -700 shades in light mode. |
| D6 | Medium | `BatchPredictPanel.tsx:307-346` | 1.3.1 | Step markers are `aria-hidden`; completed state is colour/check only, and `aria-current` covers only the active step. Add `sr-only` completed/failed text. |
| D7 | Low | `DriftReportsCard.tsx:256,279` | 1.1.1 | Arrow and sparkle text glyphs are read aloud. Use lucide icons with `aria-hidden`. |

## Group E - Settings, admin and shared UI

| ID | Sev | Where | WCAG | Finding and fix |
|---|---|---|---|---|
| E1 | High | `components/Dialog.tsx:61-92` | 2.4.3, 2.1.2, 4.1.2 | Shared dialog has Escape and an initial focus, but no Tab trap, no focus return to the opener, hard-coded `id="dialog-title"` (duplicate with nested dialogs), every open dialog reacts to one Escape (stacked dialogs all close), and nothing is focused if the body has no input/select/button. Fix: save `document.activeElement`, trap Tab, restore on close, `useId()` for the title, stop Escape propagation for the topmost dialog, focus the panel (`tabIndex=-1`) as fallback. Unblocks A1/B1/D1. |
| E2 | High | `components/CommandPalette.tsx:217-318` | 4.1.2, 1.4.3, 2.4.3, 4.1.3 | `role=dialog` without a name; input has no label; results are plain divs without `listbox`/`option`, no `aria-activedescendant`, no live result count; no focus trap or return; inline light-only colours (`#FFFFFF`, `#94A3B8` 2.56:1). Use the combobox pattern (input `role=combobox aria-expanded aria-controls aria-activedescendant`, list `role=listbox`), an `aria-label`, theme classes. |
| E3 | High | `index.css:149,152` (`.hint`, `.help`: `text-ink-500 dark:text-ink-500`), plus 628 `text-ink-500` with no `dark:` | 1.4.3 | Hint text is 3.67:1 on dark cards, 4.12 on the page, 3.08 on ink-800. Change to `dark:text-ink-400` in both classes and add a project-wide rule such as `html.dark .text-ink-500 { color: #a1a1aa }` (or sweep). Highest-leverage fix in the audit. |
| E4 | High | 105 usages in 65 files, e.g. `Layout.tsx:207,286,534,659,665,746,767,824,921` (nav group headings 11px), `Dialog.tsx:121`, `CommentsPanel.tsx:161,166,181,192,393,403`, placeholders in `index.css:114,125` | 1.4.3, 1.4.11 | `text-ink-400` and ink-400 placeholders used as text (2.56:1). Rule: ink-400 only on dark backgrounds or purely decorative; otherwise ink-500 (light) with `dark:text-ink-400`. Nav headings and placeholders matter most. |
| E5 | High | `pages/AuditLogViewer.tsx:203-206` | 2.1.1, 4.1.2 | Expand/collapse is `<tr onClick>` only: no button, no `aria-expanded`. Add a chevron `<button aria-expanded aria-controls>` in the first cell. |
| E6 | Medium | `index.css:169-171` (pills), `pages/AccountSettings.tsx:70,115,122,179,204,255,284`, `pages/UsagePlan.tsx:258,314,354`, `pages/Signup.tsx:139` | 1.4.3 | Light pills fail (see table); `text-red-600` is hard-coded and fails on dark (3.67:1). Use `.error` plus `text-danger-700 dark:text-danger-400` and -700 pill text in light. |
| E7 | Medium | `components/Layout.tsx:303` | 2.4.1, 2.4.3 | No skip link; `<main>` has no `id`/`tabIndex=-1`, and focus is not moved to the `h1` on route change. Add a "Skip to content" link as the first focusable element and focus the page heading in a route-change effect. |
| E8 | Medium | `Layout.tsx:513-530,497` | 4.1.2, 2.4.3, 1.4.1 | Workspace switcher trigger lacks `aria-haspopup`/`aria-expanded`; Escape does not return focus; the current workspace is shown only by background tint. Add the attributes, restore focus, add `aria-current="true"` plus a check icon. |
| E9 | Medium | `pages/Login.tsx:116`, `Signup.tsx:139-141,177`, `ForgotPassword.tsx:70`, `ResetPassword.tsx:111-114` | 4.1.3, 1.4.1, 3.3.1 | Errors are plain `<p className="error">` (not announced). The Signup password rule turns red as the only invalid cue, with no `aria-describedby`/`aria-invalid`. Add `role="alert"` and wire `aria-describedby`/`aria-invalid`. |
| E10 | Medium | `components/AIAdvisorWidget.tsx:118,129` | 1.4.10, 1.1.1 | Fixed `w-[380px]` panel is wider than a 375px viewport. Use `w-full sm:w-[380px]`. Close glyph is a text `x`; use lucide `X aria-hidden`. |
| E11 | Medium | `pages/AdminUsers.tsx:57`, `ApiKeysScreen.tsx:183`, `AuditLogViewer.tsx:141`, `QueueAdmin.tsx:151,221` (11 columns), `Secrets.tsx:91`, `Webhooks.tsx:85`, `WorkspaceMembers.tsx:203`, `Schedules.tsx:85` | 1.4.10 | Tables in `card overflow-hidden p-0` with no `overflow-x-auto`: columns clip at 375px. Introduce a shared `<TableScroll>` wrapper or add the class. |
| E12 | Medium | `pages/WorkspaceMembers.tsx:288` (role select, only `title`), `pages/Approvals.tsx:259` (textarea placeholder-only), `components/ui/Select.tsx:20` (relies on the caller passing aria) | 1.3.1, 4.1.2 | Add `aria-label` (member email + "role"), label the comment textarea; make `Select` require `aria-label` or `id` in its props type. |
| E13 | Low | `index.css` and `animate-*` usages (0 `motion-reduce:`) | 2.2.2, 2.3.3 | Add a global `@media (prefers-reduced-motion: reduce)` that disables `animate-ping/pulse`, the drawer slide and the shimmer. |
| E14 | Low | `pages/GitRepositories.tsx:107`, `Secrets.tsx:85` | 1.3.1 | `h1` to `h3` jump. |
| E15 | Low | `pages/ApiKeysScreen.tsx:93` | 1.1.1 | `✓` text glyph (also violates the no-glyph constraint). |
| E16 | Low | `components/Dialog.tsx:121` | 1.4.3 | Close button has conflicting classes `dark:text-ink-500 ... dark:text-ink-300` and a non-hover `dark:bg-ink-800` (permanent grey fill). Use `text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50 hover:bg-ink-100 dark:hover:bg-ink-800`. |
| E17 | Low | `pages/UsagePlan.tsx:63-67,94-101` | 1.4.1, 4.1.2 | Meter colour (blue/amber/red) is the only near-limit cue; add `aria-valuetext` ("8 of 10, near limit") and a visible text badge at 80% and 100%. |

---

## Counts

| Group | High | Medium | Low | Total |
|---|---|---|---|---|
| A Workspaces and data | 2 | 5 | 3 | 10 |
| B Studio | 2 | 5 | 3 | 10 |
| C Runs | 4 | 3 | 3 | 10 |
| D Deploy and monitoring | 1 | 5 | 1 | 7 |
| E Settings, admin, shared UI | 5 | 7 | 5 | 17 |
| Total | 14 | 25 | 15 | 54 |

## Suggested fan-out order

1. E1 (Dialog), E3/E4 (tokens) and E7 first, since they are shared; then A1/B1/D1 migrate to `Dialog` in parallel.
2. C1/C2 (`PlotlyFigure`) once; this also fixes D2.
3. Add one shared `TableScroll` wrapper, then A6/B7/C6/D3/E11 are mechanical.
4. Label sweeps (A4, B5, C5, D4, E12) are independent per file.
