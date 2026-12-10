# Review: POL-C1 (PKG-C1) — branch feat/studio-v2-polc1, 9 commits + 1 uncommitted file

Diff: review-pol-c1.diff (4968 lines, reviewed in passes; deleted files skimmed only).

### Spec Compliance
- Issues found (C1-1..C1-15 all addressed in code; three defects below).
- Cannot verify from diff: 409 localisation of `trial_is_promoted_to_a_pipeline_un` (code path uses `errorMessage`; test claims localized text, passed); dark/375px rendering (no browser run, per brief).

### Strengths
- Role hook now fails closed with a `loading` flag; adopted in all named callers; viewer gating on Promote, Notes, Train, Delete is consistent.
- Server `q` filter is applied before paging, LIKE-escaped, length-capped, authz unchanged (viewer role); API test covers case, paging total, no-match and `%` literal. `test_runs.py -k list_project_runs` passes (I ran it).
- Retry-safe two-step submit in NewExperiment (ref + signature, stale experiment cleanup).
- Dead-code removal is clean; `DynamicForm.helpers` correctly kept and its test moved.
- Typecheck clean (with the uncommitted file present). Lint shows only pre-existing errors in untouched files (`api/errors.ts` x2, `AlgorithmTuning.tsx` warning).
- Vitest: ExperimentDetail, TrialDetail.actions, ProjectRuns (22 tests), NewExperiment and useProjectAccess pass.

### Issues
#### Critical (Must Fix)
None.

#### Important (Must Fix)
1. **ModelCard.test.tsx new tests fail (2 of 4 in the file), deterministically** (run alone: `offers Promote to editors`, `hides Promote from viewers and explains why`). The component only shows `NoPipelineEmptyState` when the probe `plotsApi.forRun` rejects with a "not yet promoted" error (`ModelCard.tsx:72,372`); the new `describe('ModelCard promote')` never mocks `forRun` to reject (the DOM in the failure shows the metrics/plots view). The report's "vitest on all touched files passes" is wrong. Fix: in that describe's `beforeEach`, `vi.mocked(plotsApi.forRun).mockRejectedValue(new Error('... not yet promoted ...'))` (match what `isNoPipelineError` checks), keep both assertions.
2. **Merge conflict with feat/studio-v2** (`git merge-tree`): `apps/web/src/api/endpoints.ts` `DatasetSuggestedTask` (integration added `reason_code?: string` + `params?`; C1 added `reason_code?: string | null`). Resolve by keeping integration's fields. Only that file conflicts.
3. **C1-5 will be a no-op after merge.** A2 landed `reason_code` with a different catalogue: `data:quality.reason.<camelCase(code)>` with `params`, via `suggestionReasonText` in `components/dataQuality.helpers.ts`. C1's `suggestionReason()` in `NewExperiment.tsx` looks up `experiments:newExperiment.suggestion.reason.<code>` (keys that no one adds) and so always falls back to the English server text. Fix at merge: replace `suggestionReason` with the A2 helper (`NewExperiment.tsx` ~line 128 of the diff hunk) and drop the unused `i18n` import / key-lookup; update the NewExperiment test that covers the mapping.
4. **Commit the uncommitted TrialDetail.tsx change** (see ruling). HEAD alone does not type-check.

#### Minor (Nice to Have)
- `ProjectRuns.tsx`: `setPage(0)` called inside the `setQ` updater (side effect in a state updater; double-fires under StrictMode). Compare `q` via a ref or reset the page in the debounce callback.
- `NewExperiment.tsx`: while the role is loading and nothing is missing, the helper text under the button is blank (no "checking permissions"). Cosmetic.
- `NewExperiment` stale-experiment cleanup swallows the delete error (`.catch(() => undefined)`); if the name is unique-constrained, the following create could fail with a confusing conflict. Best effort is documented; acceptable.
- Delete-experiment confirm compares typed text with `displayExperimentName(name)`, not the raw name; fine if that is what the dialog displays (it is).

### Ruling on uncommitted apps/web/src/pages/TrialDetail.tsx
The diff is one line: adds `canEdit: boolean;` to the `OverviewTab` props type. Committed HEAD already destructures `canEdit` and passes it from the parent, so without this line HEAD fails `tsc` (TS2339). It is complete and correct: **commit it** (e.g. "fix(web): type canEdit prop on TrialDetail OverviewTab"). Do not discard.

### Assessment
**Task quality:** Needs fixes
**Reasoning:** Implementation matches the package and the server filter is sound, but two new ModelCard tests fail, the type fix is uncommitted, and the C1-5 mapping targets a catalogue that conflicts with what A2 shipped (plus one textual merge conflict in endpoints.ts).

CHANGES

Must-fix:
1. Fix ModelCard.test.tsx `ModelCard promote` tests: mock `plotsApi.forRun` to reject with the "not yet promoted" error so the empty state renders.
2. Commit the pending TrialDetail.tsx `canEdit: boolean` prop-type line.
3. Resolve the endpoints.ts conflict by keeping the integration `DatasetSuggestedTask` fields.
4. Rewire `suggestionReason` in NewExperiment.tsx to A2's `suggestionReasonText` / `data:quality.reason.*`.


## Verification (fix round 1, re-review)

Branch feat/studio-v2-polc1 at 63deedb1 (fix commits df6f1fb3, aeb6c34e; merge of feat/studio-v2 clean, no conflicts, the `?dataSource=` preselect and suggestionReasonText both present). Vitest run singly, single fork, in apps/web:
- NewExperiment.test.tsx: 12/12 pass
- TrialDetail.actions.test.tsx: 7/7 pass
- TrialDetail.tuneHistory.test.tsx: 4/4 pass
- ProjectRuns.test.tsx: 7/7 pass
- ModelCard.test.tsx: 4/4 pass
- `npm run typecheck`: clean

Must-fixes:
1. ModelCard promote tests: satisfied; `plotsApi.forRun` mocked to reject with "not yet promoted" (ModelCard.test.tsx:82), tests pass.
2. TrialDetail `canEdit: boolean` prop type: committed (TrialDetail.tsx:768), tree clean, typecheck passes.
3. endpoints.ts conflict: gone; integration `reason_code?: string` kept (endpoints.ts:2122).
4. suggestionReason rewired to `suggestionReasonText`; old helper and i18n key lookup gone from NewExperiment.tsx; test "uses the localized reason for a known reason_code and the server text for an unknown one" passes.
Minor: ProjectRuns page reset moved out of the setQ updater (aeb6c34e).

Verdict: APPROVE
