# Task 23 report: batch predictions and production UI (web)

**Status:** DONE
**Worktree / branch:** `.worktrees/sv2-t23`, `feat/studio-v2-t23` (base 64a3373a). Not pushed, not merged.

## Commits

- `9d2389e6` feat(web): batch predict panel (upload, progress, download, column errors)
- `59039a80` feat(web): Studio v2 restyle of deployment, drift and monitoring pages
- `04090fca` docs(revamp): release note for T23 (one line appended under "Session 2026-11-11 — Studio v2" / Added)

## What was done

### WIP review
The interrupted implementer's WIP (`api/types.ts` `BatchJob`, `api/endpoints.ts` `batchPredictionsApi`,
`BatchPredictPanel.tsx`, `batchPredict.helpers.ts`) matched the server: `_serialise()` fields,
`error_details = {missing_columns, extra_columns, expected_columns}`, `options.ignore_extra_columns`,
`.csv/.xlsx/.parquet`, 202 + job on upload, 409 on download before success. Kept it, then added:

- `batchPredictionsApi.download` parses a Blob error body back to JSON so `errorMessage()` shows the server's `detail`.
- `uploadErrorMessage()`: 413 (reads the MB cap from the detail), 415, 400 empty file, 409 inactive deployment into plain English.
- `describeJobError()`: parse error, no rows, prediction failure, missing model, each mapped to one plain sentence; raw server text sits under a collapsible "Technical details" (lucide ChevronRight, no native marker).
- Recent-jobs list keeps polling while any listed job is still queued or running.

### Panel behaviour
The panel shows three steps: Upload file, then Predict, then Download. It lists the columns the model expects (from the pipeline input schema) and offers a header-only template CSV. Upload % comes from the browser. While the job is queued or running the bar is indeterminate, with no percentage (the API reports none). When the job succeeds it shows the API's row count and a download button. When the columns don't match, it lists the missing and extra column names as chips. If extra columns are the only problem, it offers "Run again ignoring extra columns". Inactive deployments get a notice and uploads are disabled.

### Pages
- **DeploymentDetail:** new "Batch predict" tab. It mounts on first visit, then stays mounted (hidden) so a running job keeps polling. Also: icon stat tiles, a status pill, a plain-language access label, a Delete button with the lucide Trash2 icon, and a Details card. DriftAlertsPanel, DriftReportsCard and RetrainingPanel are unchanged.
- **Deployments:** Card table at 640px and wider. Below that it switches to stacked rows. Shared helpers live in `components/deploy/deploymentStatus.ts`.
- **DriftDashboard:** icon tiles, a Card with an InfoTooltip explaining the severity rule, a search field with an icon, a SegmentedControl severity filter, deployment links, and stacked rows on phones. The inner 60vh scroll is gone (pagination already limits the length). DriftAlertList (T24) is unchanged.
- **Monitoring:** two Cards. Each rule reads as a sentence, toggles with a Switch, and asks for confirmation before delete. Mutation errors now show on screen. Metric chips have readable names and the chart has a transparent background (works in dark mode). The new-rule dialog stacks at 375px, reports invalid JSON instead of throwing, and keeps the metric as free text with a datalist of suggestions (the server accepts any metric key).
- DeployExportPanel (T44) is not used on these pages (it lives in RunResults / TrialDetail) and was not touched.

## Tests run (apps/web, single files)
- `npx tsc --noEmit -p .`: clean
- `npx eslint src/pages src/components/deploy src/api/...`: clean
- `npx vitest run src/components/deploy/batchPredict.helpers.test.ts`: 10 passed
- `npx vitest run src/components/deploy/BatchPredictPanel.test.tsx`: 9 passed. Covers: expected columns, upload and polling through to download, missing/extra column list, rerun ignoring extras, plain-language parse error, unsupported file, 413 message, inactive deployment, download from the recent list.
- `npx vitest run src/pages/tabs.test.tsx`: 3 passed (updated for the Batch predict tab)
- `npx vitest run src/pages/productionPages.test.tsx` (new): 3 passed (Deployments, DriftDashboard, Monitoring)

Not run: the full `npm test` and `npm run build` (the machine is low on memory). The DriftAlertsPanel, RetrainingPanel and DeployExportPanel suites were not re-run because those files are unchanged.

## Concerns
- Drift severity is still the old client-side rule (count of features with PSI > 0.25). It is now explained in a tooltip, but not changed.
- The 375px and dark-mode layouts were checked by reading the classes, not in a browser.

## Fix round 1 (FIX_BASE 04090fca)

**Commit:** `a3326feb` fix(web): stop batch polling after repeated errors, with Retry

**Must-fix (runaway polling on error):**
- New helpers in `batchPredict.helpers.ts`:
  - `nextPollDelay(failures, base)` returns base x 2^n, and `false` once `MAX_POLL_FAILURES` (3) is reached.
  - `isPermanentPollError` treats any 4xx except 408 and 429 as permanent.
  - `hasLiveJob` ignores unfinished jobs older than `STALE_JOB_MS` (6 h).
- In `BatchPredictPanel`, a `usePollFailures` hook wraps each queryFn and counts consecutive failures; a success resets the count. The job and recent-list queries use `retry: false` and take `refetchInterval` from `nextPollDelay`, so polling backs off and then stops. A 4xx stops it at once.
- When polling stops, a `PollError` alert shows the server message and a Retry button. Retry resets the counter and refetches. Before polling stops, the message says "Trying again...". The job spinner is hidden once polling stops.
- The recent list keeps its last rows on screen next to the error. A job stuck queued for more than 6 h no longer keeps the list polling.

**Minors:**
- Failed rows in Recent jobs now show a one-line reason.
- When no file is in memory, the extra-columns advice now says "upload the file again with 'Ignore extra columns' turned on".
- The Monitoring busy state is now per rule row.
- At 375px the DeploymentDetail six tabs already scroll horizontally: the shared `Tabs` component has `overflow-x-auto` and `shrink-0` buttons. I set the page grid to `grid-cols-1` (minmax(0,1fr)) so the tab strip cannot widen its column and cause page-level horizontal scroll.

**Tests (single files):**
- `tsc --noEmit`: clean. eslint on touched files: clean.
- `batchPredict.helpers.test.ts`: 13 passed (+3: backoff/stop, permanent errors, stale jobs).
- `BatchPredictPanel.test.tsx`: 14 passed (+5):
  - Job polling stops after 3 network errors; no more calls after waiting; Retry recovers the job.
  - A 404 stops polling after a single call.
  - Recent-list polling stops after 1 success plus 3 failures; Retry refetches.
  - A job stuck for hours does not keep the list polling.
  - A failed job's reason shows in its Recent jobs row.
- `productionPages.test.tsx`: 3 passed. `tabs.test.tsx`: 3 passed.

Still not checked in a real browser (375px, dark mode).
