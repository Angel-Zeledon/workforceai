# Task 40b re-review, fix round 1 (a982d413..36db53ab)

Verdict: Changes requested (one small Important item).

Note: the original review file (task-40b-review.md) does not exist in either .superpowers dir; I judged against the "Fix round 1" list in the report plus the brief. Focused tests (tabs, pagination, AuthGate) pass: 12/12. Layouts judged by reading only.

## Finding status (from the report's fix-round list)
- Data kinds: WorkspaceDetail stat uses all sources; DataSourcesSection empty-state copy updated. Kind filter left to Task 39 per ruling. OK.
- ForecastWorkbench tabs (Forecast/Decomposition/Residuals/ACF-PACF): OK. Plotly queries are hooks at top level so tab switches reuse cache. No hex left in the file (the ACF/PACF plots are PlotlyFigure from the backend; nothing to flag).
- DriftDashboard: paginated with clampPage, both filters reset page, sticky header inside max-h-60vh scroll, hex replaced by pill-success/warn/danger and text tokens with dark: variants, tiles use card-tight; grid is 2 cols on mobile so no 375px overflow. OK.
- WorkspaceDetail Projects / Data sources tabs, projects paginated: OK. No filter, so no reset needed. All actions (New project, data upload inside DataSourcesSection) still reachable.
- Pagination with clampPage added to Datasets versions, Connections, Secrets, GitRepositories, Notebooks, ApiKeys, Approvals, Monitoring rules, Workspaces, WorkspaceMembers, Lineage edges, Analyses: all derive `page = clampPage(raw, total)` and pass the clamped value to Pagination. OK. Schedules/Webhooks/Templates/StudioList/DataSources already clamp inline.
- Two columns at xl (ApiKeys, LLMSettings, Analyses, Approvals): present; children collapse to one column below xl, no fixed widths. OK.
- AdminWorkspace model library in collapsible `details` (dark classes present); Lineage graph max-h-[60vh] overflow-auto. OK.
- Tabs keep stateful children mounted: DeploymentDetail PredictTester stays mounted via `hidden` wrapper (tested). Other tabbed pages (TrialCompare, ExperimentDetail, RunResults, WorkspaceDetail, Forecast) hold their state in the parent or only render query-backed content; acceptable. RunResults "Deploy & export" is an empty marked slot as required.
- Minors: drawer Escape scoping and conditional focus restore, text-only h1 on Studio/RunDetail/TrialDetail, PageHeader subtitle wraps below md, AuthGate Sign out + dark text, single-child fragments removed: all verified in the diff.

## New findings
1. Important: Approvals does not reset page when the status filter changes. src/pages/Approvals.tsx:81 `onClick={() => setFilter(f)}` leaves `pageRaw`; after switching, the list lands on the stale page (clamped only if too short). Fix: `onClick={() => { setFilter(f); setPage(0); }}` (setPage is declared at line 64, move it above if needed).
2. Minor: RunResults sort change (RunResults.tsx toggleSort ~167) keeps the current page, so the user stays on page N of a re-sorted list. Reset with `setModelsPage(0)` in toggleSort.
3. Minor: Remaining hex in Lineage.tsx:26-34 (KIND_COLOR) and :211 (arrow fill) are SVG node/edge colours; judged Minor, acceptable as categorical data colours (no dark-mode variant needed beyond contrast of mid-tone fills).
4. Minor: ApiKeysScreen key table rows still use light-only classes (`hover:bg-ink-50`, `text-ink-900`, `border-ink-200` without dark:) at the table body; pre-existing but now more visible on a two-column page. Add dark: variants.
5. Minor: LLMSettings.tsx body indentation of the new grid wrappers is inconsistent (prettier will reformat; lint passes).
