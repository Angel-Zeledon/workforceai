# Task 6 re-review, fix round 1 (637b3692..33700051)

Note: no task-6-review.md exists in the sdd directory, so the original findings were taken from the task prompt's list and the report's "Fix round 1" summary. Verified by reading the diff and code; TrainingOverlay.test.tsx + useRunProgress.test.ts: 13/13 pass.

## Per-finding status
- ETA divisor excludes baseline: addressed (useRunProgress.ts: divisor = runningUserCount). See N1 for a residual numerator inconsistency.
- Backgrounded-run chip: addressed. PipelineStudio keeps backgroundRunId, renders TrainingChip (own useRunProgress poller, stops on terminal, unmounts with page); links to /runs/:id or results; dismissible when done/failed; cleared on new train.
- Nav once with replace: addressed (ref guard + { replace: true }; StrictMode test asserts exactly one call).
- aria-live + focus on failure: addressed (sr-only role=status announces only on algoIndex change; heading tabIndex=-1 focused on failed).
- Poll errors surfaced with retry: addressed (lost-contact notice, Retry after >=3 failures, run poll keeps going while data undefined; stops on terminal; refetchInterval is query-owned so no leaked timers).
- Minors: Back to algorithms clears executedRunId (done); first trial error + run log link (done); cancelled treated as terminal (done).

## Test loosenings
The two getAllByText changes in PipelineStudio.test.tsx are acceptable: the text now legitimately appears twice (visible line + sr-only announcement). They still assert presence. New overlay/chip tests strengthen coverage. Mild weakness: nothing asserts polling actually stops on terminal.

## New findings
- N1 (Minor) useRunProgress.ts ~L52-66: ETA numerator `remaining` still counts a queued/running baseline while the divisor ignores it, so ETA is over-stated by one avg duration during baseline run (new test encodes 6000 where user-only remaining gives 4000). Fix: count remaining over `user` only.
- N2 (Minor) useRunProgress.ts trials refetchInterval: with non-empty items that are all terminal but run still pending (trials created lazily), polling stops permanently; conversely a stale "running" trial under a failed run polls forever while mounted. Fix: `if (terminal && !items.some(running/queued)) false; else if (!terminal) 1500`.
- N3 (Minor) PipelineStudio.tsx: backgroundRunId is not cleared on spec/route change within the page; low impact.

No Critical or Important open items. Verdict: Approved.
