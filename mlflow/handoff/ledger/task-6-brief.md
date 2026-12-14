## Task 6: Web — training loading screen

**Do:** `src/components/TrainingOverlay.tsx`: shown over the studio content
after Train until the run reaches a terminal status. Matches the mockup's
step 2: full-height panel (min 400px), background radial gradient
(`#ffffff` → `#f4f6fb`; dark: `ink-950` → `#0b1020`), a `<canvas>` network
animation (≈70 points drifting, lines between points closer than 120px with
alpha `(1 - d/120) * 0.28` in `#2563eb`, points filled with the blue→cyan
gradient; resize-aware; `requestAnimationFrame` cancelled on unmount; when
`prefers-reduced-motion: reduce` draw one static frame). Centered glass card
(`bg-white/80 backdrop-blur border`, 16px radius): title "Training", line
"Algorithm **k of N** · <model name of the trial currently running>", line
"About <ETA> left" / "Estimating time left…", and a 4px progress bar with the
brand gradient whose width = finished/total. Data: reuse the run/trials
polling of `PipelineStudioRunStatus.tsx` (extract a shared hook
`useRunProgress(runId)` returning `{total, finished, failed, runningModel,
etaMs | null, status}`; ETA = mean duration of finished trials × remaining
÷ max(1, parallel workers observed running) — if any input is missing, `null`).
On success navigate to the results view (Task 7; until then `/runs/:runId`);
on failure show the error with a "Back to algorithms" button. A small
"Run in background" ghost button hides the overlay without cancelling. Tests:
hook math (ETA null before first finish; correct k/N); overlay renders
numbers from mocked API; reduced-motion path does not loop. Release-notes
entry.

**Depends on:** Task 5.

---

