# Task XA report: group A accessibility fixes (workspaces, projects, data)

Worktree `.worktrees/sv2-xa`, branch `feat/studio-v2-xa`, base `38ee22fa`.
Commit: `b9486541` fix(web): group A accessibility fixes for workspaces, projects and data. Not pushed or merged.

## Status: DONE (all group A High and Medium fixed inside group A files; the Lows are fixed too)

| ID | Sev | Fix |
|---|---|---|
| A1 | High | `AnalyzeDatasetModal.tsx` moved to the shared `Dialog` (its current props: `title`, `size="lg"`, `footer`). Gives the dialog an accessible name (`aria-labelledby`), Escape, initial focus, the backdrop and the lucide close icon. Removed the `bg-white/80` overlay and the `✕` glyph. The "Analyzing `name`" `<Trans>` line now sits at the top of the body, because `Dialog.description` is a plain string. Focus trap and focus return arrive when E1 merges. Also added dark variants to the headings and body text, and changed the risk-flag chips to `text-warn-700 dark:text-warn-400`. |
| A2 | High | `Analyses.tsx`: the analysis name cell is now a `<button>` that calls `onOpen`. Row click stays as an extra. The `→` glyph is now an `aria-hidden` lucide `ChevronRight`. |
| A3 | Medium | `DatasetExploreModal.tsx`: a warning with a column renders as a `<button>` (warnings without a column use a `<div>`). The `×` pair separator is an `aria-hidden` lucide `X`. `TabButton` now exposes `aria-pressed` (the active tab was shown visually only). |
| A4 | Medium | Added an `aria-label` to the search/filter inputs in `ColumnPickerModal`, `DatasetExploreModal` and `SampleDatasetsBrowserModal`, using the existing placeholder keys. |
| A5 | Medium | `DataProfile.tsx`: the histogram is wrapped in `role="img"` with a summary label (column, bin count, min to max, tallest bin). The correlation heatmap is wrapped the same way, and its label points to the top-pairs list below it. On the `DatasetExploreModal` SVG heatmap, `role="img"` plus a label point to the top-pairs list above it. New keys: `data:profile.histogramAria_one/_other`, `data:profile.correlationAria`, `data:explore.heatmapAria` (en and es). |
| A6 | Medium | Added an inner `overflow-x-auto` wrapper to `Analyses.tsx` (the list and history tables) and to `Notebooks.tsx`. `Connections.tsx` and `Lineage.tsx` belong to group E, so I did not touch them (see below). |
| A7 | Medium | Changed `text-ink-400` used as text or icon to `text-ink-500 dark:text-ink-400` in `ColumnPickerModal` (x3), `DatasetExploreModal` (x4), `DataQualityPanel` and `ProjectMembersSection` (x2). Also swept the group A pages: `Workspaces`, `WorkspaceDetail`, `WorkspaceHome`, `ProjectDetail`, `UseCaseTemplates`, `Analyses`, `Datasets`, `DataProfile`. `AIAdvisorWidget.tsx` (E) and `ModelLibrarySection.tsx` (D) are not ours. |
| A8 | Low | Changed the `h1` to `h3` skips to `h2`: `Workspaces` (card title and empty state), `ProjectDetail` (empty state), `DataProfile` (overview, correlations, missing and quality tab headings), and `Notebooks` (empty state). The styling classes did not change. |
| A9 | Low | In `GetStartedChecklist`, the pending ring is now `border-ink-500 text-ink-500 dark:text-ink-400`, and the done title gained a dark variant. In `ProjectDetail` RunStatsPill, `✓ n` / `✗ n` became lucide `Check`/`X` (`aria-hidden`) followed by the visible count (`aria-hidden`) and an `sr-only` "n succeeded" / "n failed" (existing `project.runStats.*` keys). |
| A10 | Low | In `WorkspaceDetail`, the hint uses `text-ink-500 dark:text-ink-400`. In `WorkspaceDetail` and `Workspaces`, the required `*` is `aria-hidden` (the inputs already had `required`). |

## Tests

- `npm run typecheck`: clean. eslint on all changed `.tsx` files: clean.
- vitest, all passing: `AnalyzeDatasetModal.test` (4), `DatasetExploreModal.test` (6), `workspaces.i18n.test` + `data.i18n.test` + `i18n.test` (56), `DataProfile.test` + `GetStartedChecklist.test` + `DataSourcesSection.test` (17), and `workspaces.i18n.test` again after its edit (17).
- New tests:
  - The AnalyzeDatasetModal is a dialog named "AI dataset consultant" and Escape calls `onClose`.
  - The DatasetExploreModal filter has an accessible name, and a column warning is a button: Enter on it switches to the Columns tab (`aria-pressed`).
  - The heatmap has an `img` role with a summary label.
  - `workspaces.i18n.test` now opens an analysis by keyboard (focus the name button, then Enter) instead of clicking text.

## Files outside group A that the audit lists (not edited, for their owners)

- `pages/Connections.tsx:79,248`, `pages/Lineage.tsx:196,291` (group E): the A6 table scroll wrapper and the A8 `h1` to `h3` skip.
- `components/AIAdvisorWidget.tsx:200` (group E): the A7 `text-ink-400`.
- `components/ModelLibrarySection.tsx:133` (group D): the A7 `text-ink-400`.
- `components/Dialog.tsx` (group E, E1): A1 now depends on E1 for the Tab trap, focus return and `useId` title.

## Notes

- A cheap extra I left alone: the DatasetExploreModal sample-table `<th onClick>` (select column) only works with a mouse. The column list on the right already offers the same action by keyboard.
- Line endings: these files are LF in the index, so all edits were written as LF.
