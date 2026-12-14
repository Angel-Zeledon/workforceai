# task-pipeux - column-first pipeline editor

Branch `feat/studio-v2-pipeux` (worktree `.worktrees/sv2-pipeux`), feat/studio-v2 (FINDINGS-C, FLOWBAR, FINDINGS-A) merged in. Not pushed. API and stored spec shape unchanged.

## What it is
One page, three parts, always one click apart, in the URL (`?stage=columns|models|review`, `?step=<id>`), so browser Back works. They read as sub-steps of "Pipeline" in the flow bar: a vertical list at the left on xl+ (icons, current marked with a bar, done / needs attention icon, one line of state), compact tabs under the flow bar below xl. The bars above are measured, so it sticks right under them (92px today).
- **Columns** (default). One-line dataset strip (replaces the "Data" stage, per the coordinator). Table with a row per column: type icon + plain label, badges (target, date index, looks like an ID, always the same), sample values, distinct values, % empty, and its transformations as ordered chips. "Choose..." opens in the row (no dialog) the operations valid for that type, in plain groups, recommended first, one line each, less common ones folded, "No changes" explicit. Picking applies at once. A chip opens in place: change the operation, settings with "?", before/after of that column, remove, earlier / later, Done. Several rows -> sticky bar "Choose for N columns" (says "For 3 of 4 columns" when an operation fits only some). Suggestions in plain text in the row with Apply and a "?" reason (`recommendationReasonText`); "Apply all N suggestions" with undo. Search + type filter. Rows become cards on phones.
- **Steps in order** (left rail on xl in every part; folded card above the table below xl): click any step from anywhere -> one panel with operation (changeable), columns, settings, before/after, Save / Cancel / Delete. Menu: earlier, later, duplicate, off/on, delete (undo). Alt+arrows and drag reorder. Steps that would fail say why before saving.
- **Across several columns**: PCA, feature selection, correlation / variance removal, row normaliser; "Use" adds the step and opens it.
- **Models**: AlgorithmsStep without inner scroll boxes; every change is handed up at once (`onChange`).
- **Review & run**: summary with "Change", step chips, Check without running, Train N models (reason in words when not possible + Go to Models), run status, latest results, earlier runs.
- Header: Save version, version picker, saved / unsaved text, comments menu. Saving keeps the part and the open step.

## Rules decided (helpers in `components/columnBoard.helpers.ts`)
- Fill / Scale / Encode / Remove are exclusive per column: picking another one swaps it (said in the group heading, with undo).
- A column already replaced (one-hot, date parts...): new operations go right BEFORE the replacing step (appending would be invalid); another replacing operation takes its place.
- Text operations take one column per step (the engine requires it); the forecast target is never mixed with others.
- Renames are followed through later steps (edit, remove).
- Editing settings of a shared step from a column splits it; invalid typing is kept on screen but not applied, and says so.
- Leaving a step editor any way but Cancel keeps finished changes (undo notice); unfinished ones wait, marked "Not finished", and are not saved.
- Accepting a recommendation is now a local change with undo (it used to save a version at once).
- New columns are shown as "Replaced by new columns: ..." in the row once a preview has shown them, instead of greyed rows (a one-hot of 50 categories would add 50 rows; the engine does not let later steps use them anyway).

## Removed
StepWizard (slides), RecipeRail, Stepper and their keys/tests (useful ones ported). Raw rule ids no longer shown in RecommendationsPanel; it starts folded (`defaultOpen`).

## Release-notes text
**Pipeline editor: column first.** The step wizard and the horizontal rail are replaced by a table with one row per column: what it looks like and which transformations it has, chosen, changed and removed in place; several columns at once; all suggestions in one click with undo. Any step can be reopened and redone from the list of steps. Columns, Models and Review & run are always one click apart and in the URL.

## Tests
One file at a time (a multi-file `singleFork` run shares the DOM and cascades failures):
- columnBoard.helpers 55, ColumnBoard (with StepList / StepEditor) 30, PipelineStudio 41, PipelineStudio.history 9, AlgorithmsStep 24 + forecast 8 + validation 10 + i18n 8, RecommendationsPanel 14, i18n parity 26, stepWizard.helpers 15, catalogLocalizer 6, hyperparamHelp 4: all pass.
- `tsc -b --noEmit` clean; eslint clean on src/pages, src/components, src/i18n (before the fix round) and on every touched file (after).
- `PipelineStudio.linkedDataset` (full shell, no render loop) failed only on its 5 s timeouts on this busy machine; with 20 s it passes (17.8 s). `studio.i18n` 14/14 (two stale expectations fixed).
- Still failing, in files this branch does not touch: `experiments.i18n` (3, NewExperiment / ExperimentConfigForm) and `studio.a11y` "ExperimentConfigForm names every control". NOT confirmed on the base (that run was cancelled).
- Not run: the full suite, `vite build`, Python suites.

## Screenshots
`qa-shots/pipeux-<width>-<lang>-<theme>-<view>.png`: 1280 es light / en dark, 1536 es light / en light, 390 es light / en dark; views columns, columns-full, choose, chip, step, models, review (plus bulk, empty, applied, scrolled for 1280-es and 390-es; leave for 1280-es). Real app in headless Chrome with the flow bar, against a mock API (fixture catalogue, invented dataset): never against the real API.

## Not done / follow-ups
- Setting names and enum values inside the "?" forms are still the engine's (e.g. `limits`), with localized help.
- Learn lessons still describe the old wizard (separate task).

## Fix round 1 (review: CHANGES) - commit 2653a458
Blocks deploy, all with tests:
1. Back after a save: replaced versions are remembered per query client (old id -> new id); a POP / REPLACE onto one resolves to the newest while rendering (the old version is never loaded, later edits survive) and the URL is replaced. The version picker (PUSH) still opens old versions.
2. Version A's draft into B: the load of another version resets the step being edited, and settling waits until the steps on screen belong to the loaded version.
3. Trying another operation: the editor keeps the columns the user chose (`wanted`) and prunes from those; the "left out" notice is derived, so it stays while something is left out and columns come back.
4. Rename collision: `stepProblems` reports it (kind `rename`, like the server's step_rename_collision; swapping names is fine), the panel keeps the typed name on screen without applying it, `renameLater` dedupes. A whole-step edit now also carries its later steps (`replaceStep`).
Follow-ups:
- 4: `hooks/useLeaveGuard.ts` asks (in-app Dialog) on links (profile, flow bar, sidebar), programmatic navigation, version picker, browser Back / Forward; plus beforeunload. The profile link asks instead of opening a new tab.
- 5: `qc.setQueryData` in save.onSuccess: search, ticked rows and scroll stay, Check keeps its result.
- 6: turning a step off / on, or its columns changing from the board, merges into an open draft.
- 7: arrows on a closed operation select open the list instead of applying (showPicker); changing the operation from a chip offers undo.
Left for later: review follow-ups 1-3 and 8-15.
Constant fill typing is now the engine's (FINDINGS-A); the client conversion was removed.
- Follow-up 4 was checked in headless Chrome: the first version did not stop the browser's Back (the router's own popstate listener ran first and left the page). Fixed with `hooks/popGuard.ts`, imported by main.tsx before the router. Re-checked: Back between parts does not ask; Back out of the editor asks, Cancel stays with the edits, Leave leaves (`qa-shots/pipeux-1280-es-light-leave.png`).
- The last tsc / eslint / test run, after that popGuard change (main.tsx, useLeaveGuard.ts, popGuard.ts), was stopped by the system for low memory and NOT re-run. Everything before it was green (history 9, PipelineStudio 41, tsc, eslint).
