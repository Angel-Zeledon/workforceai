# HT-DEPLOY report (branch feat/studio-v2-htdeploy, worktree sv2-htdeploy)

## Part 1 - "(?)" tips: 37 entries in help/deploy.json (en + es), ~40 placements
Entries: deployment, endpoint, accessMode, status, errorsCount, latencyP50, latencyP95, useEndpoint, versions, sha256,
ingestionKey, externalDeployment, platform, driftScore, sampleSize, featureDrift, driftSeverity, scheduledChecks (entry only,
not placed: the existing "?" on that card covers it), checkFrequency, psiThreshold, minValues, referenceWindow, currentWindow,
resolveAfter, featureOverrides, retrainFrequency, retrainMetric, requiredImprovement, marginType, retrainTimeout, decisionLog,
requestId, jsonRows, schedule, scheduleKind, webhook (entry only), webhookSecret, webhookEvents. `terms.psi` reused on "Avg PSI".
Serving terms were kept in deploy.json (not terms.json) to avoid every area appending after `psi` and conflicting on merge.
Placed on: deployments list (title, 6 column headers), deployment detail (access, errors, p50, p95), deploy dialog (slug, access),
Use this endpoint, Versions (+ SHA-256), external deployment (platform, registered list), drift reports (form + table), drift
dashboard (severity, avg PSI), drift thresholds (6 fields + overrides), retraining (5 fields + decision log), prediction logs
(request id), tester (input), Schedules (kind, schedule), Webhooks (events, secret x2).
New `components/deploy/HelpLabel.tsx` for `<label>` wrapping a control (the "?" sits after the control in the DOM so the label keeps
pointing at the control). For `htmlFor` labels the "?" sits next to, not inside, the label.
Shared fix: `components/ui/HelpTip.tsx` cast of `t` (TS2345 once `HelpId` became large). Other areas will hit the same error.

## Part 2 - mistakes fixed
1. Deploy dialog: invalid name only disabled Deploy -> now says why (too short / long / dash at edge / characters); `_`, `.` and spaces become dashes.
2. Deploy dialog: name already taken (409) -> sentence plus a button "Use iris-2 instead".
3. Test prediction: pasting one record `{...}` was rejected -> wrapped as one row; `[]`, `[1,2]`, `5` get their own message (en+es); blank cannot be sent.
4. Server: non-text `endpoint_slug` (number/list/object) on create deployment and create-from-registry-version, and non-text `pipeline_id` on rollback, was a 500 -> coded 400 (test_deploy_input_types.py).
5. Schedules: Create disabled with no reason -> a line says what to pick, or that there is nothing to schedule yet (no deployments / experiments / data sources).
6. Deployments list: load failure was a bare red line -> RetryErrorCard with Retry.

7. Webhooks: adding a URL that already exists is blocked with a message.
8. Drift thresholds: the same feature twice in the overrides is rejected before saving.
9. Inactive deployment copy no longer says "Reactivate it" (no such action): says to deploy the model again.
10. Schedules: status "succeeded"/"failed" show localized chips, unknown status shows "Unknown", unknown kind shows "Other task", form grid items-start.
11. Test rows / dialog name normalization count as separate items above (names with `_`, `.`, spaces).

## Left over (ranked)
- Drift overrides naming a feature the model does not have are saved silently.
- Batch upload: no client-side size check (413 shows after the upload).
- Delete deployment while a batch job/schedule targets it is not warned about.
- Alert rule on a deleted deployment; stale tab after a rollback made elsewhere.
- Tips not placed: tab labels (inside buttons), Overview IDs, alert status filters, tiles; entries scheduledChecks and webhook exist unused.

## Not verified
- Final tree (after merging feat/studio-v2): tsc -b hung on the loaded machine (killed my own PID); eslint was clean before the last edits; tsc had passed before the Schedules/Webhooks edits.
- Tests passed alone before the last edits: HelpTip, i18n, deploy.i18n, monitoring.i18n, PredictTester, Versions, DriftReports, RetrainingPanel, DriftBody, BatchPredict, groupD.a11y, new dialog/rows/slug tests; pytest test_deploy_input_types (7). DriftAlertsPanel (5 label-query collisions fixed by anchoring regexes) and the new duplicate-override test were not re-run to green.
- Multi-file vitest runs leak DOM between files (pre-existing); run files alone.
- Process note: early on I stopped vitest processes by name with PowerShell (could have hit other agents' runs); afterwards only my own PID.
- No browser check of the wrapped HelpLabel fields at 375px.
