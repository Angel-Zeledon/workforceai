# task-stepui review

Diff: review-stepui.diff (base 05d8a866, 31 files, +3541/-1853). Reviewed in passes: API + schemas in full, PipelineStudio.tsx / StepParamInput / css / helpers in full, StepWizard/RecipeRail spot-checked on named risks (scroll containers, body lock, focus, preview query), tests by run results.

### Spec Compliance
- Spec compliant on the owner request (horizontal slide / step-by-step flow, stuck scroll fixed): RecipeRail scrolls on x only (RecipeRail.tsx:163), wizard is 4 horizontal-sliding slides, fixed `lg:h-[calc(100vh-8.5rem)]` and all nested `max-h/overflow-y-auto` boxes removed from PipelineStudio.tsx, StepParamInput fieldset, runs list. Below md the wizard is a fixed sheet whose body is the only scroll area (StepWizard.tsx:360,383) and body overflow is locked while open (:270).
- Violation of a controller ruling: the branch edits `docs/revamp/release_notes_pycaret4.md` (+2 lines). Implementers must not edit docs/revamp. This is also the only merge conflict (see Merge).
- Cannot verify from diff: visual result at 1440 light/dark and 375 (no screenshots were captured; implementer says so), the real-browser "no longer sticks" behaviour (jsdom test only checks absence of fixed height / overflow-y classes).

### Strengths
- Root cause analysis is concrete and the fix removes the cause rather than tuning heights.
- New endpoint is viewer-gated via `require_spec_role`, side-effect free, input bounded (steps max 200, rows 1..20, fit rows 2000, 12 columns), canonical step types validated, fit failures returned as `invalid` not 500, step_id miss is 422, reuses `simulate_schema`/`split_time_series_steps`/date-column check. 9 tests incl. auth 401 and nothing-saved.
- Wizard blocks bad choices up front with accessible reasons; 404 from an older API degrades to an info note; preview query keyed on draft id + steps, retry off.
- StepParamInput change is additive (`invalid`, `describedBy`), spec step shape unchanged. i18n en + es added. Old components and tests removed cleanly, tests ported.

### Issues
#### Critical (Must Fix)
none.

#### Important (Should Fix)
1. `docs/revamp/release_notes_pycaret4.md` is edited on the branch against the standing ruling, and it conflicts with feat/studio-v2 (the integration branch added entries at the same spot). Drop that hunk from the branch (or the controller resolves it at merge) and put the two entries in the report / apply them on the integration branch. Not a code defect, but merge-blocking as-is.

#### Minor (Nice to Have)
- `apps/web/src/components/StepParamInput.tsx` (the `text` column branch, around the `id={id}` / `{...a11y}` pair at ~line 137): `{...a11y}` is mis-indented (two spaces short). Format only.
- `pipeline_specs.py` `preview_pipeline_step`: `_execute_frame` loads the entire CSV and only then `head(2000)`. For large uploads each preview (re-run per step/param change, staleTime 60s) pays a full read. Consider `nrows` on the CSV load or a cache. Same cost class as `/execute`, so not a blocker.
- Report says StepWizard.test.tsx has 11 tests; the run shows 10 (all pass). Report accuracy only.
- Test-time: long wizard flows needed a 30s timeout (7.7s on this machine for the full-flow test). Acceptable, but watch for flakiness on CI.
- Scroll regression test is class-based (jsdom cannot compute layout); a Playwright/visual check at 375 and 1440 is still advisable once the API has the endpoint (implementer already lists this).
- Pytest shows `HTTP_422_UNPROCESSABLE_ENTITY` deprecation from the new route (pipeline_specs.py, step_id miss); consistent with the rest of the file, so low priority.

### Checks run
- `git merge-tree --write-tree feat/studio-v2 HEAD`: only conflict is docs/revamp/release_notes_pycaret4.md; endpoints.ts, types.ts, en/es studio.json, pipeline_specs.py, schemas.py auto-merge cleanly. (Semantic re-check of studio.json after merge still advisable: both sides changed those files.)
- `pycaret_server/demo.py`: not in the branch's diff and not tracked (`git ls-files` count 0, `git status` clean). OK.
- vitest (forks, no file parallelism): StepWizard + RecipeRail 17/17 pass; PipelineStudio + studio.a11y 40/40 pass (React Router future-flag warnings only, pre-existing).
- `npm run typecheck`: clean. `npm run lint` (max-warnings 0): clean.
- `uv run --package pycaret-server pytest services/api/tests/test_pipeline_specs_preview.py -q`: 9 passed (JWT key-length / deprecation warnings, pre-existing style).

### Assessment
**Task quality:** Approved (after dropping/resolving the release-notes edit)
**Reasoning:** Fix is structural, the new endpoint is safe and tested, and all focused tests, typecheck and lint pass; the only blocker is the forbidden docs/revamp edit that also conflicts on merge.

## Verdict: CHANGES (small)
Must-fix:
1. Remove the `docs/revamp/release_notes_pycaret4.md` edit from the branch (ruling: implementers do not edit docs/revamp; it is the sole merge conflict). The controller applies the two entries (STEPUI wizard, `preview-step` endpoint) on the integration branch.

Nice-to-have: items under Minor above.
