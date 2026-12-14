# task-pipeux review (independent, read-only) - head 34031efa vs 79f2410f

### Verdict: CHANGES (4 small blockers, all local to the web editor)

### Spec Compliance
- Compliant with the brief (3 parts instead of 4 is the coordinator's ruling). Server/engine untouched (diff only under apps/web).
- Not verified: visual widths, dark mode, real browser. No vitest run; helpers exercised with an esbuild script kept outside the repo. Blockers 1-3 come from reading the code, blocker 4 was reproduced.

### Strengths
- Opening / navigating never rewrites steps: the loaded array is kept by reference, `dirty` compares JSON, unknown types, missing columns, empty columns and disabled steps pass through untouched. AlgorithmsStep does not call onChange on mount.
- Order rules match `simulate_schema` (changes_columns, rename follow-through, consumed before/after). 800 columns: every helper call < 25 ms.
- No dangling imports of StepWizard / RecipeRail / Stepper. en/es key sets equal (463); literal editor keys found all exist. Old deep links (no ?stage/?step) land on Columns; unknown ?step falls back to the board.
- Preview 404 / unavailable / error, deleted dataset and no dataset all have a worded state; no crash path found.

### Blocks deploy
1. **Back after Save/Check/Train reopens the OLD version** - PipelineStudio.tsx:258-264 (a stage change pushes history on the current spec id) + 499-507 (save replaces only the current entry). Scenario: v1, edit Columns -> Models -> Review -> Train (auto-saves v2, replaces URL) -> browser Back -> `spec-v1?stage=models`: v1 loads from cache, all edits look gone, header says all saved. If the user edits and saves there the server makes v3 from v1 (PATCH has no conflict check, services/api/pycaret_server/api/pipeline_specs.py:695-715): v2's work is silently dropped from the newest version. Stages were not in history before, so this is new, and it is the main flow.
   Fix: keep a ref map oldId -> newId filled in save.onSuccess; when the page lands by POP (`useNavigationType()`) on a superseded id, `nav(newest + search, { replace: true })`. The version picker is PUSH, so it still opens old versions. Test: save on a later stage, history back, expect the new id and the edited steps.
2. **Settling a step draft after the spec changed writes version A's steps into version B** - PipelineStudio.tsx:364-371 with 189-216. Version picker (search dropped) or Back while a step editor is open with a finished change: in the same commit the load effect does setSteps(B) and then the settle effect runs `settleDraft` from the closure with A's steps -> setSteps(A + draft). B is shown with A's steps and B's model selection, "Unsaved"; Save/Train stores that mix. Happens when B is already cached (e.g. the version just edited).
   Fix: in the load effect, when not `keepDrafts`, set `lastEditing.current = editingId` (or guard the settle effect on `loadedForSpecId === spec.data?.id`). Test with both versions in the cache.
3. **Trying another operation and coming back silently loses columns** - StepEditor.tsx:139-158. `changeOperation` / `changeParams` prune from `draft.columns`; going back to the step's own operation restores `params` but not the columns, and `leftOut` becomes [] so the warning disappears. Scenario: saved fill "most frequent" on [age, city]; pick median, pick most frequent again -> [age] only; leaving any way but Cancel settles it into the pipeline and it trains without city.
   Fix: prune from `step.columns` (or the last explicit user selection) rather than the already pruned draft; keep the notice while any of `step.columns` was left out by pruning.
4. **Renaming through an existing name moves another column's operations** (reproduced) - ColumnOpPanel.tsx:115-127 applies per keystroke, columnBoard.helpers.ts:185-203. Rename x, typing "age2" when a column `age` exists and any later step uses `age`: at "age" the names merge, at "age2" every later `age` becomes `age2`: the imputation of the real `age` now points at x, and a shared step ends as ['age2','age2']. No problem is shown afterwards.
   Fix: treat a new name that already exists at that point (or is another mapping target) as a param error (typed but not applied), report the collision in `stepProblems` (server: step_rename_collision), dedupe in renameLater.

### Can follow (ordered)
1. columnBoard.helpers.ts:345-353: the swap path ignores "one column per step" for text. One-hot shared by [a,b] (both text), bulk pick TF-IDF -> one tfidf step with 2 columns (reproduced; flagged 'single', but Save is refused 422 until split by hand). One replaceOperation per column when `single`.
2. Swapping into a consuming operation strands later steps of the column: ordinal -> one-hot, or fill -> remove column in the panel, with a scaler after it (reproduced; flagged 'consumed', server rejects). Drop the later ops with an undo notice, or do not offer it.
3. Removing one column from a PCA whose n_components equals its column count: no client problem, Save 422 (reproduced). Add to stepProblems.
4. Unsaved work lost on in-page links: DatasetStrip.tsx:81 (profile link) and the flow bar leave with no warning; accepting a recommendation no longer saves by itself, so more is at stake than before. Add the `beforeunload` guard TrialDetail.tsx:1454 already uses and open the profile in a new tab. Best in this deploy if cheap.
5. Save unmounts the whole editor (`spec.isLoading`, PipelineStudio.tsx:570): scroll, search, filter, ticked rows and open row are lost on every save; and Check while dirty can lose its own result (validate answers before the new version's GET -> :213 setValidation(null); pre-existing race, now on the main path). One fix for both: `qc.setQueryData(['pipeline-specs', updated.id], updated)` in save.onSuccess before navigating (the key blocker 1 touches anyway).
6. Open draft dropped silently when the same step is toggled off/on from the rail, or an unfinished draft when a board pick joins that step (changeSteps :291-299). Merge `enabled`, or say so.
7. OperationSelect is a native select that applies on every change: arrow keys on a closed select walk through operations, each one replacing the step (settings lost, shared step split, no undo in ColumnOpPanel.tsx:129-142). Add an undo notice at least.
8. Viewers: no read-only state (useProjectAccess not used): they can edit locally, see Train enabled and get a 403. Same as before.
9. Forecasting: only an explicit date column is blocked; the server also refuses the auto-detected one at save (pipeline_specs.py:248-270), so the board offers operations that 422. `likelyDateColumns` is already imported.
10. StepEditor: a selected column missing from the dataset has no check box (only "Clear" removes it), so fixing a "missing" step means reselecting all columns.
11. Edits in ColumnOpPanel / AlgorithmCard are not disabled while a save is in flight, and are lost if made then.
12. Manual values of an algorithm in Automatic are lost when leaving Models (component-local draft; selectionFromEntries drops them).
13. StepPreview.tsx:47 query key has no dataset/spec id: same step ids in two pipelines (copies) can show the other one's preview for up to 60 s.
14. Fill chosen after scale/outliers runs after them (append rule); valid but surprising.
15. Undo while a row panel of the undone step is open leaves an empty open row (ColumnOpPanel.tsx:87).

### Assessment
**Task quality:** Needs fixes. The mapping and the board are solid; the blockers are history/version handling plus two silent column/step changes. Each is a few lines plus a test.

---

## Re-review 1 - 2653a458, ad2bfe21, af9cbe82 (by reading; nothing run)

### Verdict: CHANGES (1 blocker, two one-line edits)

### Blocks deploy
1. **The leave guard can trap the user when the page shows its error / loading line** - PipelineStudio.tsx:554 (guard active on `dirty || unfinished.size > 0`), early returns :645-650, ConfirmDialog only rendered in the main tree (:1069). `spec.error` is also set when a *background* refetch fails while `spec.data` is still there (React Query keeps data, status error). Scenario: unsaved edits, laptop wakes / Wi-Fi reconnects (refetchOnReconnect, staleTime 30 s), the GET fails once and on its retry -> the editor is replaced by the error line, `dirty` is still true, and the dialog is not rendered: every link and the sidebar do nothing, Back is bounced, with no message. Only a reload gets out, losing the edits. Same with an unfinished draft when the next version fails to load.
   Fix: `if (!spec.data)` at :648 (keep the editor when data exists; the error line pre-dates this, the trap is new), and `useLeaveGuard(loaded && (dirty || unfinished.size > 0), ...)` so it is only active when the dialog can be shown. Test: dirty, refetch rejects, editor still there / a link out still asks.

**Gate before deploy (not a code finding):** the report says tsc / eslint / tests were not re-run after the popGuard change (af9cbe82). Run tsc, eslint, PipelineStudio.history.test and PipelineStudio.test once on that head.

### The 4 blockers: fixed (each scenario traced)
1. Back after save: old id -> newest resolved at render for POP / REPLACE, so v1 is never loaded; URL replaced inside `bypass`; chains v1 -> v2 -> v3 resolve; picker PUSH removes the entry and opens the old version. The map lives in the tab: after F5, Back still reaches the old version (can follow).
2. Draft leak: load effect clears lastEditing unless a save is moving, settle waits for `loaded` and `loaded` is in its deps. Cached and uncached paths both end on B's steps.
3. Columns: pruning from `wanted`, notice derived; untick removes, left-out ones come back. 
4. Rename: clash computed on the edited result before applying, typed text kept on screen; backspacing through an existing name no longer applies; `stepProblems` simulates the rename at once like the server; renameLater dedupes.

### Follow-ups 4-7: done
- 4: see guard checks below. 5: PATCH and GET use the same `_serialize_one` after a refresh and the columns are JSON (order kept), so setQueryData does not leave the page "Unsaved"; editor stays mounted, check result survives. 6: enabled / columns merge into the open draft. 7: arrows open the list, browsers without showPicker keep their behaviour, undo from the chip.

### Guard / popGuard checks (no other problem found)
- popGuard: one inert capture listener at startup, does nothing unless a handler is set; only the dirty editor sets it, the cleanup removes only its own. No other page is affected.
- navigator.push/replace are patched only while active and restored on cleanup (StrictMode mount / cleanup / mount is symmetric). Session expiry and sign out: AuthGate unmounts the editor, cleanups run before `<Navigate>`'s effect, so the login redirect is not held.
- Query-only navigation (stages, steps) passes. beforeunload only while active, removed after.
- Repeated Back: second Back queued before the bounce lands ends on the editor with the dialog open; entries with no router idx are let through (no trap); Back out of the document is beforeunload's. Leave keeps the door open 500 ms, then re-arms.

### Can follow
- `samePage` is also used for pushes: the version picker onto a version this tab saved over does not ask, so unsaved edits are lost silently. Use it for pops only.
- columnBoard.helpers.ts:249-260 `replaceStep` renames later steps one column at a time: swapping or chaining names in one whole-step edit (a->b, b->a / a->b, b->c) merges the later steps of both columns (allowed by stepProblems). Map all names in one pass. Very rare.
- StepEditor `wanted` is not resynced if the step changes underneath (undo notice, rail, board) while the editor is open.
- Earlier follow-ups 1-3 and 8-15 stay open, as the report says.

**Task quality:** Approved once the blocker above is fixed and the gate is green.
