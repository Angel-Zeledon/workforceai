# POL-E review (PKG-E Deployments & monitoring)

Diff: review-pol-e.diff (three-dot vs feat/studio-v2). merge-tree with integration: clean (no conflicts).

### Spec Compliance
- Issues found: E5 viewer gating does not match the API's role checks (Important #1).
- No `confirm()` left in DeploymentVersionsCard, MonitoringBody, deploy/, monitoring/ (grep clean).
- E3/E4 reason codes: all 18 retrain patterns match the real `_settle` strings in retraining.py (checked against the source); en/es keys and `{{params}}` agree for every code (checked by hand; drift_* params in drift_monitor.py match placeholders). Unknown code falls back to the English `reason`/`message`.
- E6/E7 form validation: server only requires name/metric/comparator/threshold/destination_kind and valid enums (api/monitoring.py:91-108); it does not validate window>0, destination shape or URL. The web form is stricter (finite threshold, integer window>0, http(s) URL / email list) and builds `{webhook_url}` / `{url}` / `{to}`, the shapes documented in monitoring.py. Not contradictory.
- Cannot verify from diff: E2, E9-E13 visuals.

### Tests run (post-merge, one at a time)
- DeploymentVersionsCard 4/4, RetrainingPanel 9/9, monitoring.i18n 9/9, deploy.i18n 13/13: pass.
- test_drift_alerts_retraining.py: 37 passed, 1 failed in the full-file run (test_external_deployment_drift_alert_and_acknowledge). It passes when run alone (31s). Order/timing-dependent; not confirmed on the integration base. Touches acknowledge, not the new code paths. Re-run on the base before treating as a regression.
- ruff check + format on touched Python: clean. (ESLint on touched web files not re-run: machine memory.)

### Strengths
- Reason-code approach keeps English `reason` as source of truth and the UI falls back gracefully; tooltip shows the technical text.
- Good test for classify_decision_reason incl. numeric params and None; drift check tests assert code and params.
- Rule form: inline kind-specific destination field, localized validation, reset on close/save, ConfirmDeleteDialog reuse.

### Issues
#### Critical
none
#### Important
1. Viewer gating mismatch (E5): the monitor-tab controls are gated with `canWrite` (= not viewer/service_account) but the API requires workspace admin for them. `PUT /deployments/{id}/drift-settings` and `POST /deployments/{id}/drift-check` use `_require_admin` (api/drift_alerts.py:216, 261); `PUT /deployments/{id}/retrain-settings` uses `_require_admin` (api/retraining.py:181) and Run retrain now goes through `POST /schedules/{id}/run-now`, also `_require_admin` (api/schedules.py:511). Non-admin writers (editor-class roles) still see Save / Check now / Run retrain now and get a 403. Fix: pass `isAdmin` from `useWorkspaceAccess` (DeploymentDetail.tsx:73,244,246; deploy/MonitorTab.tsx:38,288) as the prop for DriftAlertsPanel thresholds card and RetrainingPanel (keep `canWrite` for Acknowledge, which the API allows for non-read-only roles), and update the tests accordingly. Note `isAdmin` is false until the role loads, so decide on the flicker behavior (hide until known, or mirror canWrite's "unknown = allowed").
#### Minor
- retraining.py `_REASON_PATTERNS` reverse-parses English prose, so it silently degrades to English if a message is reworded. Add a test that runs real `_settle` paths or at least a guard that every code has en+es keys with the params the regex emits (no such parity test exists for the new `monitoring:*.reasons.*` keys, unlike errors.json via test_error_codes).
- `retrain_run_ended` interpolates the raw status (`failed`/`cancelled`) into the Spanish sentence untranslated, and drops `detail` (only visible in the title tooltip).
- DriftCheckResult.reason_params typed `dict[str, Any]` with positional `*not_enough_code` unpacking is hard to read; keyword args would be safer.
- The first-time-visible `<fieldset disabled>` wraps the whole card for viewers; fine, but verify the Check now result note still reads for viewers (it is hidden with the button, OK).

### Assessment
**Task quality:** Needs fixes
**Reasoning:** The reason codes, i18n parity, dialogs and form validation are solid and tests pass post-merge, but admin-only actions are exposed to non-admin writers, so E5 does not match the API.

CHANGES
1. Gate drift-settings Save, Check now, retrain-settings Save and Run retrain now on `isAdmin` (API uses `_require_admin`), not `canWrite`; keep `canWrite` for Acknowledge; update tests.
2. Re-run test_external_deployment_drift_alert_and_acknowledge in the full-file run on the integration base to confirm the one failure is pre-existing flakiness, not from this branch.
