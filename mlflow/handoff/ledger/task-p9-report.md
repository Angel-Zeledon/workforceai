# Polish package P9 — dark mode and colour-token sweep (report)

Worktree `.worktrees/sv2-p9`, branch `feat/studio-v2-p9`, base 6bc100fa.

## 1. Undefined semantic shades

A grep of `apps/web/src` for `(danger|success|warn|accent|ink)-<shade>` against `tailwind.config.js` found that
`accent` and `ink` are complete (50–950), and every gap is in `success` / `danger` / `warn`, which only had
50/500/600. Shades in use but not defined: `danger-200/300/400/700/950`, `success-200/300/400/700`,
`warn-200/400/700`. They appear in DatasetExploreModal, EventLogDrawer, PipelineStudioRunStatus, PipelineStepBlock,
SampleDatasetsBrowserModal, WorkerLoadCard, PredictTester, DataProfile, Connections, GitRepositories and
RegisteredModelDetail (13 more files than the 6 in the brief). No CSS `@apply` or dynamic `danger-${x}` uses.

**Choice: add the missing shades to the config.** I did not map each use to a defined shade. The existing
50/500/600 values are exactly Tailwind `emerald` (success), `red` (danger) and `amber` (warn), so the three
scales are now the full 50–950 ranges of those palettes. 50/500/600 do not change, so nothing already rendering
changes colour. Why this route:
- every use (`text-danger-700` with `dark:text-danger-300`, `ring-warn-200`, `dark:bg-danger-950/30`) is the
  standard Tailwind light/dark recipe, so authors clearly expected full scales; with them defined, each class
  renders as written.
- mapping 30+ uses onto three shades would squash light/dark pairs (for example, 700 and 300 text both
  becoming 600/500) and lower contrast.
- accent and ink are already full scales, so the config is now consistent.
P2's remap in LLMSettings (`danger-50/500/600`) stays valid and was not touched.

I checked with `npx tailwindcss`: the generated CSS now contains `text-danger-700`, `dark:text-danger-300`,
`dark:bg-danger-950/30`, `border-danger-200`, `ring-warn-200`, `text-success-700` and `border-success-400`.

## 2. `<pre>` boxes without dark variants -> `CodeBox`

Only one of these boxes is actually a one-time secret: the API-key token, which P2 had already fixed inline. The
other six identical boxes hold suggested-config JSON (AnalyzeDatasetModal, DeploymentReviewModal,
DriftAnalysisModal, ExperimentDesignerModal, FailureDebuggerCard) or the audit-log payload (AuditLogViewer, x2).
All share one class string, so they now use a new `src/components/ui/CodeBox.tsx`:
- `rounded border font-mono text-xs overflow-x-auto`, light `bg-white border-ink-200 text-ink-900`, dark
  `bg-ink-950 border-ink-800 text-ink-50` (P2's recipe);
- `compact` gives `p-2` (audit log) and the default is `p-3`;
- `raw` sets `data-i18n-ignore` for JSON or token content. The three boxes that lacked it now have it; the
  translated "no payload" text is not marked raw.
i18n: none of the boxes shows hard-coded copy. The only text that is not data, `auditLog.payloadNone`, already
goes through `t()`, so the catalogues are unchanged.
In the same AuditLogViewer block I added dark variants to the table header, row border/hover, expanded-row
background, the `text-ink-900` value spans, the breadcrumb hover and the neutral status tone.

## 3. Plotly charts -> `usePlotlyTheme()`

`src/hooks/usePlotlyTheme.ts` follows the T30 pattern (`resolveTheme(useUIPrefs((s) => s.theme))`) and returns
zinc tones: font ink-600/ink-400, strong text ink-800/ink-200, grid ink-200/ink-700, plus the app font family
(Geist instead of `Inter`, which the app does not load). It also exports `PLOT_COLORS`, which names the
hard-coded series hues (sky-400, its 12% band, orange-500, green-500, purple-500). Their values are unchanged,
because these mid-tones read well on both themes.
- TrialDetail `TuneHistorySection`: the inline T30 code is replaced by the hook; series use `PLOT_COLORS`.
- TrialDetail `EnsembleContributionSection` (the compare chart): font colour and grid now follow the theme
  (they were fixed at `#52525b` / `#e4e4e7`), and the bars use `PLOT_COLORS`. The hook is called before the
  early return.
- The same fixed light values existed in more charts, so these use the hook too: TrialsCard leaderboard chart
  (axis font and grid; bar value labels used `#27272a`, which was unreadable on dark, and now use
  `strongColor`), DataProfile histogram and correlation heatmap (font and grid), and TrainingChart (it had
  Plotly's default font and grid; the theme is now added to the `useMemo` deps).
- Not touched: Monitoring.tsx, which already uses theme-neutral mid-grey (`#71717a`, grid `rgba(113,113,122,.2)`),
  and PlotlyFigure, which renders backend figures.

## Release notes

One `FIXED` line appended at the end of "### Fixed" in "Session 2026-11-11 — Studio v2".

## Verification

- `npm run typecheck` is clean.
- eslint is clean on all 15 touched or new web files.
- vitest, 3 files per batch, 18 files and 109 tests, all pass: AnalyzeDatasetModal, DeploymentReviewModal,
  DriftAnalysisModal, ExperimentDesignerModal, FailureDebuggerCard, TrialsCard, ApiKeysScreen, AuditLogViewer,
  DataProfile, TrialDetail.i18n, TrialDetail.tuneHistory, components/runs.i18n, and the admin, data, settings,
  runs, experiments and deploy i18n page suites.
- Tailwind CSS generation checked as described in section 1. Full `npm run build` was not run.

## Commits

- 44473581 fix(web): define full success/danger/warn colour scales
- e4e260f7 fix(web): shared CodeBox with dark variants for JSON/token pre boxes
- 347aaa71 fix(web): theme-aware Plotly chrome via usePlotlyTheme() (includes the release-notes line)

## Concerns

- Defining the shades makes about 30 class uses that rendered nothing start rendering (borders, rings, dark
  text). This is the intended look, but it is a visible change on those components, and nobody has checked it
  in a browser.
- Plotly reads the theme at render time. With theme `system`, an OS switch shows up on the next re-render, the
  same as the existing T30 chart.
- Changing the chart font from `Inter` (not loaded, so it fell back to system-ui) to Geist is a small visual
  change.
