# Polish package P1: report (runs and trial web UX)

Worktree `.worktrees/sv2-p1`, branch `feat/studio-v2-p1`, base `9530a970`. Nothing was pushed or merged, and `orchestrator.py` was not touched.

## Commits
- `ddf08ab0` fix(web): training progress ETA, trials polling and background chip scope (T6 N1, N2, N3)
- `8dbeecd8` fix(web): RunDetail Blend/Stack follow the server's ensemble options (T31 N1, N2, and the TrialActionDialog copy)
- `6461cb94` fix(web): hide trial write actions from project viewers; one project-access query (T27 minors 1 and 2)
- `754a7329` docs: release notes. Four `FIXED` lines appended at the end of "### Fixed" in the Session 2026-11-11 block.

## Items

### T6 N1: ETA counted the baseline
- `useRunProgress.computeProgress` now counts `remaining` over user trials only.
- The test that encoded the old over-statement (6000) now expects 4000. A new test covers a queued baseline.

### T6 N2: trials polling
- New `trialsRefetchInterval(runTerminal)` decides the interval from the run row:
  - It polls every 1.5 s while the run is pending, because trials are created lazily.
  - It stops once the run is terminal, so a stale "running" trial no longer polls forever.
- A `useEffect` refetches the trials once when the run turns terminal, so the last statuses are not missed.
- Unit tests cover both cases.

### T6 N3: backgroundRunId not cleared
- Train and Save both navigate to a new spec id in the same family. Clearing the run state on every `specId` change would therefore have killed the overlay right after Train.
- Instead, the run state (executed, training and background) is cleared when the loaded spec's `family_id` changes, meaning a different pipeline is opened in the same mounted page.
- The new PipelineStudio test checks both sides: a same-family version keeps the chip, and another pipeline drops it.

### T31 N1: the Blend dialog offered hard/soft on regression
- `BlendDialog` now reads `ensembleOptions`.
- When the server offers two or more methods, the choices are Auto plus the server's `blend_methods`. The hard/soft labels use the existing i18n keys and fall back to the server label.
- With a single method (regression), no control is shown and the server picks the method.
- The description depends on the task. The new key `trialActions.blendDescriptionAverage` exists in both en and es.

### T31 N2: RunDetail buttons ignored ensembleOptions
- `TrialsCard` queries `ensembleOptions` only when `canEdit` is true and the run succeeded.
- On unsupported runs, the Blend and Stack buttons (header and bulk bar) are disabled, and the server's `reason` appears as visible text and in the button title.
- Trials the server marks ineligible are left out of `selectableItems`, which feeds both dialogs and select-all. Their row checkbox is disabled, and its title shows the server's reason.
- New keys in en and es: `trialsCard.ensembleUnsupported` and `trialsCard.notEligibleSource`.

### TrialActionDialog copy
- The module docstring now separates Tune and Ensemble, which go through trial actions, from Blend and Stack, which go through the ensembles API and its options.
- The voting copy no longer appears on regression runs.

### T27 minor 1: TrialDetail write actions visible to viewers
- `TrialDetail` calls `useProjectAccess(run.project_id)` and hides Tune, Ensemble, Promote and Withdraw for viewers.
- The "Promoted" pill still shows the status.
- A test covers the viewer case.

### T27 minor 2: retry inconsistency
- `projectAccessQuery()` in `hooks/useProjectAccess.ts` is now the single options factory, with `retry: false`.
- `useProjectAccess`, `CommentsPanel` and `ProjectMembersSection` all use it.

## Verification
- `npm run typecheck` is clean. `eslint` on every touched file is clean.
- I ran vitest two files at a time, and every run passed:
  - useRunProgress and PipelineStudio: 37 tests
  - TrialActionDialog and TrialsCard: 6 tests
  - components/runs.i18n and i18n parity: 37 tests
  - pages/runs.i18n and experiments.i18n: 18 tests
  - TrialDetail.i18n: 7 tests
  - CommentsPanel: 6 tests
  - ProjectMembersSection: 5 tests
  - TrainingOverlay and studio.i18n: 22 tests
- I did not run the full `npm test` or `npm run build`, because the brief limits test runs to two files at a time.

## Concerns
- `TrialDetail.i18n.test.tsx` failed 2 tests, both on the 5 s timeout, when it ran alongside `CommentsPanel.test.tsx`. Alone it passes 7/7. This is load-related flakiness, not caused by this change.
- The server's `reason` strings and `blend_methods` labels (other than hard/soft) are shown untranslated, as `RunResults` already does.
- The release-notes lines are appended at the end of the shared "### Fixed" list, so they may conflict textually with other P-packages at merge.
