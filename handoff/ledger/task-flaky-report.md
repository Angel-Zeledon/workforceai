# Task FLAKY report

Branch feat/studio-v2-flaky, commit 994dd6ff (test-only, no product code touched).
Worktree: C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\sv2-flaky

## Changes per file

- apps/web/src/pages/PipelineStudio.steps.test.tsx
  - `step()` helper waits up to 10 s; stage-list lookup and the heading lookup per step use a 10 s timeout.
  - URL checks after each step click moved into a `waitFor` (10 s).
  - Browser-back `waitFor` has a 10 s timeout.
- apps/web/src/pages/PipelineStudio.drafts.test.tsx
  - Module `configure({ asyncUtilTimeout })` raised 5000 -> 10000.
  - "brings the draft from another device" and "a draft of an older version..." use 10 s finds; the unsaved check is in a `waitFor`.
  - "Discard keeps the step one is on": banner lookup and the `stage-models` check are async with 10 s timeouts (the old sync `getByTestId` after Discard is gone).
- apps/web/src/pages/experiments.i18n.test.tsx
  - "ready-to-launch summary and a different-task suggestion": per-test timeout 30000; finds and the task-suggestion checks use 10 s; the final check is a `waitFor`.
- apps/web/src/components/Layout.test.tsx
  - "last-project landing" describe: the three async tests have 30 s timeouts; every `waitFor` there has a 10 s timeout.
- apps/web/src/pages/RunDetail.test.tsx
  - Header test ("titles the run by pipeline and date...") has a 30 s timeout; all lookups are async with 10 s timeouts (the sync `getByText('succeeded')` and `getByRole('button')` after async work are now awaited).
  - Other RunDetail tests were not changed.

No assertions were removed or weakened. No fake timers are used in the five files (grep checked), so none had to be separated from real waits.

## VPS runs (vpsci.sh, same worktree commit 994dd6ff)

- flk1: TSC=0, ESLINT=0, Test Files 5 passed (5), Tests 81 passed (81)
- flk2: TSC=0, ESLINT=0, Test Files 5 passed (5), Tests 81 passed (81)
- flk3: TSC=0, ESLINT=0, Test Files 5 passed (5), Tests 81 passed (81)
- flkall (ALL): TSC=0, ESLINT=0, Test Files 208 passed (208), Tests 1889 passed (1889)

Logs: C:\Users\Jahir\AppData\Local\Temp\claude\8c5cc2b3c04225f8\256464ce-cc18-4353-9afa-f111f225c708\scratchpad\flk1.log (and flk2, flk3, flkall .log in the same folder).

## Not done / notes

- Only the header test of RunDetail.test.tsx was hardened; the other RunDetail tests were not touched because the reported failure was the header and all four runs passed.
- The runs used `vpsci.sh` from the studio-v2 worktree's LEDGER folder, as the owner specified, with a `vpsci.sh` path that is not the brief's `vpsci2.sh`.
- No runs were repeated; the results above are the first complete set on this commit.
