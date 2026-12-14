### Spec Compliance
- Spec compliant, with one copy issue (finding 1).
- Checked: 7 server tests pass (run). Studio route /projects/:projectId/pipeline-studio/:specId exists (App.tsx:89), so the navigation target is correct.
- Cannot verify from diff: clustering run end to end (implementer admits it); web 375px and dark mode visually.

### Strengths
- Reuses the single-transaction quickstart (project, data source, dataset, experiment and spec in one commit), so there is no partial creation. The HTTPException paths rely on session close rolling back.
- Auth: CurrentUser, workspace access check, and a write-role gate (viewer and service_account get 403 with a no-side-effects assertion).
- Registry test checks sample, target column, catalogue model ids and simulate_schema for every template. Clustering has no target and the test asserts task == clustering.
- Web has loading, error, empty and pending states, errorMessage, a disabled button during the mutation, lucide icons, dark classes, and no emojis.

### Issues
#### Critical
None.
#### Important
1. use_case_templates.py:844 (and :845): the card title "Fraud and risk detection" and the id "fraud-risk" present the credit-default classifier as fraud detection. The description discloses the stand-in, but the title is what users scan. Fix: retitle to "Credit default risk" (description: "Predict credit-card payment default"), keep the id or bump the version, and drop the "fraud" wording from the UI.
#### Minor
2. api/use_case_templates.py:650-667: no idempotency. A repeat call (double-click through two tabs, or a retry) creates "Churn prediction (2)" and so on. The UI disables the button while pending, so it is mitigated in the UI. Fix: accept an Idempotency-Key or document that each call creates a new project.
3. api/use_case_templates.py:634-636: the 404 "workspace not found" check runs before the membership check, so non-members can probe which workspace ids exist. Fix: call _require_access first.
4. UseCaseTemplates.tsx:327: qc.invalidateQueries() with no key refetches every query. Fix: invalidate the projects, datasets and pipelines keys only.
5. UseCaseTemplates.tsx:347-349: the loading state is plain text, not a skeleton (polish).
6. sample_data.py: _stage_quickstart now has 6 keyword args and is imported across modules as a private name; consider a small options dataclass.
7. Test gaps: no test for a repeat call or a 410 sample-missing case, and no HTTP-level test that a non-member gets 403.

### Assessment
**Task quality:** Needs fixes
**Reasoning:** The implementation is sound and atomic and authz is correct. The fraud-labelled card title overstates what the template does, which the controller explicitly forbade, so that copy must change.
