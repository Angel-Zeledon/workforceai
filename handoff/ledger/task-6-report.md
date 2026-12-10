# Task 6 report
Status: done. Branch feat/studio-v2-t6.
Added hooks/useRunProgress.ts (computeProgress + hook), components/TrainingOverlay.tsx (reuses NetworkAnimation), minimal PipelineStudio.tsx wiring (trainingRunId state, overlay replaces body), is_baseline added to trials type. Baseline counts in bar, excluded from "k of N"; "Preparing baseline" shown when only baseline runs. ETA null until first non-baseline success. Navigates to /runs/:id/results on success; failure shows error + "Back to algorithms"; "Run in background" hides overlay.
Three PipelineStudio tests updated (live status strip replaced by overlay). PipelineStudioRunStatus.tsx left untouched (still used elsewhere/tests).
Tests: new hook + overlay tests; full suite 323 pass before test update, affected files 35/35 after; typecheck, lint, build pass (--testTimeout=30000).
Release notes: "Training now shows a full-panel loading screen with live 'Algorithm k of N', ETA and progress, then opens the results."

## Fix round 1
ETA divisor excludes baseline; chip (TrainingChip) in header after "Run in background"; Back to algorithms clears executedRunId; ref-guarded replace navigation; aria-live k announcement; failure heading focus; lost-contact notice + Retry (errorUpdateCount>=3) and polling continues on error; first trial error + run log link; tests added. typecheck/lint pass; overlay/hook/PipelineStudio tests pass (--testTimeout=30000).
