# Task XC report: accessibility fixes, group C (runs, trials, results, charts)

Status: **done**. Worktree `.worktrees/sv2-xc`, branch `feat/studio-v2-xc`. Not pushed or merged upstream.

Commits:
- `4bac2c61` fix(web): accessibility fixes for runs, trials and charts (a11y group C)
- `b41a9fec` Merge branch 'feat/studio-v2' into feat/studio-v2-xc (coordinator request). No conflicts. I never touched B's ExperimentDetail or ExperimentTrialsCard, so B's C6/C7 versions stand as they are.

## Findings fixed

| ID | Sev | Fix |
|---|---|---|
| C1 | High | New `components/ChartTextAlternative.tsx` plus `chartSummary.ts`. Each chart is a named `role="figure"` with `aria-describedby` pointing to an sr-only summary built from the traces: series count, plus each series' size and min/max/last value. Bars and pies also name their highest and lowest category, and heatmaps are described as an R×C grid. The Plotly SVG is `aria-hidden`. A "View as table" toggle (`aria-expanded`/`aria-controls`) shows a long-format table with a caption, capped at 200 rows with a note. The summary decodes plotly.py 6 `{dtype,bdata,shape}` arrays, maps `tickvals`→`ticktext`, and skips decorative traces (`hoverinfo: 'skip'`, hidden). `PlotlyFigure` uses it and gains the props `ariaLabel`, `summary` and `showDataTable`. The raw `<Plot>` charts in `TrainingChart`, `TrialsCard` and `TrialDetail` (tuning history and ensemble contribution) are wrapped too, with their data and layout hoisted to typed consts. `AnomalyScoreCard` passes `ariaLabel`. |
| C2 | High | PlotlyFigure title and caption colours now come from `usePlotlyTheme()` (strongColor/fontColor). In dark mode the API figure's layout is re-coloured by `themeFigureLayout` (in `components/plotlyLayout.ts`): transparent paper and plot, font, SVG title, all `[xy]axis*` grids, ticks and titles, and the legend. Light mode keeps the API colours. The error state uses `text-danger-700 dark:text-danger-300` and the empty state uses `text-ink-500 dark:text-ink-400` (no inline hex). |
| C3 | High | Every group C file follows the ruling: `text-ink-900` gets `dark:text-ink-50`. The sparkle glyph in RunExplainerCard and FailureDebuggerCard is now lucide `Sparkles aria-hidden`. |
| C4 | High | EventLogDrawer moves focus into the panel on open, traps Tab and Shift+Tab, closes on Escape and returns focus to the opener. `onClose` is read through a ref, so a new callback identity can't re-run the effect. |
| C5 | Medium | TrialActionDialog: `useId` label/`htmlFor` pairs, hints wired through `aria-describedby`, button groups as `role="group" aria-labelledby` with `aria-pressed`, errors as `role="alert"`. TrialDetail: the promote name and description fields are labelled, the notes textarea has an `aria-label` and a hint, and the predict raw-JSON textarea is labelled by its heading. |
| C6 | Medium | Group C part: TrialDetail's three tables (hyperparameters, step params, pipeline) now scroll horizontally. ExperimentTrialsCard and ExperimentDetail were fixed by B; RegisteredModels already had a wrapper after the merge. |
| C7 | Medium | EventStream and EventLogDrawer, plus a sweep of every group C file: `text-ink-400` text becomes `text-ink-500 dark:text-ink-400`, and `text-ink-500` gets `dark:text-ink-400` (137 lines). Status text at `-600` becomes `-700 dark:-400` (16 lines). The sweep only touched lines with no existing `dark:text-`. |
| C8 | Low | TrialsCard `<tr>` no longer has `role="link"`, `tabIndex` or a key handler; the row click stays as a mouse shortcut. The model name is a real `Link` and is now the keyboard and screen-reader target. The `★` glyph is now lucide `Star` with sr-only "Best". |
| C9 | Low | TrialDetail section headings go h3→h2 and the nested h4→h3. They keep their classes, so styling is unchanged. |
| C10 | Low | `motion-reduce:animate-none` on the RunRunningCard pulse, ping and skeleton, the RunDetail live dot and the EventLogDrawer slide-in. |

i18n: new keys only in `runs`, in both en and es: `plot.*` (summary sentences with `_one`/`_other`, table labels, view/hide) and `trialsCard.chartTitle`. The JSON round-trip keeps the files byte-stable, and the parity test passes.

## Tests

- New tests: `chartSummary.test.ts` (11 tests: summaries, bdata, ticktext, truncation, dark layout theming), `PlotlyFigure.a11y.test.tsx` (7: figure name and description, summary override, keyboard table toggle, `showDataTable`, dark and light colours), `EventLogDrawer.a11y.test.tsx` (1: focus moves in, Tab wraps both ways, Escape closes, focus returns).
- `npm run typecheck` is clean before and after the merge. eslint is clean on every changed file; `themeFigureLayout` was moved out of the component for fast-refresh.
- Existing suites pass. Before the merge: runs.i18n (components and pages), TrialsCard, i18n parity, TrialDetail.i18n, TrialDetail.tuneHistory, experiments.i18n, ModelCard, EventStream, RunResults and RunResults.tasks. One TrialDetail.i18n case hit the 5 s timeout while typecheck ran in parallel; it passed alone in 3.0 s. After the merge: PlotlyFigure.a11y, EventLogDrawer.a11y, runs.i18n, chartSummary, i18n parity, TrialDetail.tuneHistory.

## Files outside group C (not edited)

- `pages/Monitoring.tsx` (D, finding D2): gets the auto summary and table already. It could pass `ariaLabel={label}` for a better name.
- `pages/Analyses.tsx` (A): gets the auto summary already. It should pass `showDataTable={false}`, since it renders the result table below the chart, and could add `ariaLabel`.
- `pages/DataProfile.tsx` (A): two raw `<Plot>` charts with no text alternative. Wrap them in `ChartTextAlternative` (same pattern as TrialsCard).
- `components/AIAdvisorWidget.tsx` (E, C3 note): `text-ink-900` with no dark variant at lines 146 and 188.
- `components/ExperimentTrialsCard.tsx`, `pages/ExperimentDetail.tsx` (B): C6 and C7, already fixed by B. `pages/RegisteredModels.tsx` (D): C6, already wrapped.

## Notes

- The ruling sweep was mechanical and line-based. A class string that gets its dark variant from a different line of the same ternary was left alone.
- Dark-mode re-colouring of API figures doesn't touch annotations, so confusion-matrix cell labels keep the contrast colours the engine chose.
