# Task 23 review (04090fca vs 64a3373a)

Ran: `npx tsc --noEmit -p .` clean; `vitest run BatchPredictPanel.test.tsx` 9/9 pass. Other suites not re-run.

## Spec Compliance

- Batch panel: upload (CSV/xlsx/parquet, drag-drop, client-side extension check) -> 3-step progress -> download -> error list. Missing and extra columns are shown as separate named chip lists, with a one-click "Run again ignoring extra columns" when extras are the only problem. Plain-language mapping for parse / no rows / prediction failure / missing model, with raw text under "Technical details". Non-expert friendly. Met.
- API contract checked against `services/api/pycaret_server/api/batch_predictions.py`: endpoints, 202 + job shape (`_serialise` fields), statuses queued/running/succeeded/failed, `error_details` {missing_columns, extra_columns, expected_columns}, `ignore_extra_columns` query param, 413/415/400/409 details, 409 on early download, `/deployments/{ref}/batch-jobs?limit=` all match the client types and endpoints exactly. The error strings matched by `describeJobError` ("could not parse", "has no rows", "prediction failed", "no resolvable model", "no longer exists") match `batch_predictions.py`.
- Download goes through axios blob + bearer token (`downloadBlob`), not a bare `<a href>`. Blob error bodies are re-parsed to JSON so the server `detail` shows. Correct.
- Multipart: no Content-Type forced; axios sets boundary. `timeout: 0` for large uploads is sensible.
- DeploymentDetail, Deployments, DriftDashboard, Monitoring restyled (PageHeader, Card, lucide, pills, SegmentedControl, Switch, dark variants, stacked phone rows). T24 `DriftAlertsPanel`, `DriftReportsCard`, `RetrainingPanel`, `DriftAlertList` still mounted unchanged. T44 DeployExportPanel not on these pages (untouched; fine).
- Constraints: lucide icons only, English copy, no emojis, no fabricated numbers (indeterminate bar while queued/running, no fake %; upload % is the browser's). Docs edit is one appended line. Dark variants present throughout.

## Strengths

- Contract fidelity with the server is very good, including edge cases (slug refs, 409 on download, blob error bodies).
- No invented progress; honest indeterminate state.
- Panel stays mounted (hidden) after first visit so a running job keeps being followed; recent-jobs list also revives in-flight jobs from earlier visits.
- Restyles preserve all prior functionality (columns, pagination, filters, links); additions only (deployment links in drift table, confirm-on-delete, mutation errors surfaced, invalid JSON no longer throws in NewRuleDialog).
- Tests assert real behaviour (upload args, polling to success, download call args, column chips, rerun with ignoreExtra, 413 message, inactive).
- Severity tooltip text matches the actual `severity()` rule (>=1 above 0.25 = medium, >=3 = high; drifted >0.1).

## Issues

### Critical
None.

### Important

1. `apps/web/src/components/deploy/BatchPredictPanel.tsx` (job `useQuery`, `refetchInterval`): the interval only checks `q.state.data?.status`. If the poll starts failing (404 job, 401, server down) the last cached data stays non-terminal, so it polls every 1.5 s forever (react-query keeps the interval on error; the retry only governs each attempt). The error text shows, but requests never stop. Fix: stop (or back off) when `q.state.status === 'error'` and `q.state.fetchFailureCount`/`errorUpdateCount` >= ~3, or when the error is a 4xx; give the user a "Retry" button. The same applies to the `recent` list query (`pollMs * 2` while any job is non-terminal, even on error), and a job stuck "queued" in the DB keeps the list polling indefinitely: consider a cap on age.
2. Polling stop on unmount is handled by react-query, and terminal states stop it correctly (verified in code). No leaked timers found. The one gap is item 1, so no further action.

### Minor

1. `BatchPredictPanel.tsx` `FailedStep`: "Run again ignoring extra columns" is only offered when `file` is still in memory. Opening a failed job via "View" in Recent jobs (file null) shows the advice "turn on Ignore extra columns" but no way to act on it; fine, but the text could say "upload the file again with ...".
2. `BatchPredictPanel.tsx` Recent jobs: failed jobs get an Eye button only; there is no way to see why it failed other than opening it (OK), but the row shows only a "Failed" pill. Optional: show a one-line reason.
3. `Monitoring.tsx` `RuleRow`: `busy` disables every row's switch and delete while any one mutation is pending. Harmless; could be per-row.
4. `Monitoring.tsx` MetricChart: Plotly colors are hard-coded (`#2563eb` line, `#71717a` font, grid `rgba(113,113,122,.2)`); readable in both themes thanks to the transparent background, but not token-driven.
5. `DriftDashboard.tsx`: severity remains the old client-side heuristic (noted by the implementer; now explained in a tooltip). Acceptable.
6. Tests: `productionPages.test.tsx` mocks `DriftAlertList` and `tabs.test.tsx` mocks the new panel, so wiring of the real T24 components on these pages is covered only by their own unchanged suites (not re-run by the implementer). No tests were deleted or weakened. There is no test for the polling stop on error (see Important 1) or for unmount.
7. 375px and dark mode were verified by class reading only (stated in the report). Layout classes look right (stacked rows under `sm`, single-column dialog grid, wrapping stepper, `min-w-0` / `truncate`), but the six-tab strip in DeploymentDetail at 375px relies on the shared `Tabs` component scrolling; worth one visual check.

## Assessment

**Approved** with one recommended fix (the runaway-polling-on-error behaviour is a real but low-probability problem; it does not break the spec flow). Treat Important 1 as should-fix before merge, but it is not a blocker for the task's acceptance criteria.

## Must-fix list

1. Stop or back off polling of `['batch-job', id]` (and the recent list) when the query is in an error state or after repeated failures; add a test for it.
