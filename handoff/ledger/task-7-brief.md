## Task 7: Web — results screen

**Do:** New page `src/pages/RunResults.tsx` at route
`/runs/:runId/results` (inside `<Layout>`), reached from the overlay and the
stepper. Uses existing run + trials endpoints (see `TrialsCard.tsx`,
`TrialCompare.tsx`, `api/runs.py` serialisation which already returns
duration_ms and size_bytes). Layout in the new style: header (pipeline/run
name, task, dataset, started/finished time); a "Best model" highlight card
(top trial by the run's sort metric — use the same ranking logic the
leaderboard already uses; direction-aware) with its key metrics and buttons
"View details" (→ existing trial detail route) and "Download" (existing
artifact download endpoint if present; omit the button otherwise); a sortable
table of all trials (model name, every metric column the trials have,
training time formatted, model size formatted, status with lucide icons for
succeeded/failed/running), failed trials show their error on expand; a
"Train again" button returning to the Algorithms step of the spec. Existing
`RunDetail` remains reachable via "Run log". Tests: ranking direction
(e.g. RMSE ascending vs Accuracy descending), formatting, failed-trial row.
Release-notes entry.

**Depends on:** Task 3 (and Task 6 links into it).

---

