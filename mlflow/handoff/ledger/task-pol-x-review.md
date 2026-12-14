# POL-X review (PKG-X) - feat/studio-v2-polx

### Spec Compliance
- Compliant: X-1..X-12 all implemented per the diff (review-pol-x.diff, 2677 lines, read once).
  - X-1 get_configured_setting (enabled row wins, else latest saved; enabled kept in payload); upsert bumps updated_at.
  - X-2 single `llmSettingsKey`/`useLlmSettings`, no stray keys left (grep). PipelineAssistantPanel change is the query hook only.
  - X-3 Accept-Language interceptor (client.ts) -> `request_language` -> `language_directive` appended in router.consult for all 7 ConsultationContext sites.
  - X-4 `verdict` enum in schemas/prompts/postprocess, client mapping with legacy-prefix fallback.
  - X-5 admin-only form (fieldset disabled), Dialog for Clear. X-6 honest status + /datasets link. X-7 error+Retry, viewer gating, Escape/focus. X-8 explicit Analyze + Retry. X-9 hint. X-10 dark variants + pills. X-11 provider labels. X-12 copy.
- Cannot verify from diff: Spanish copy quality; typecheck/lint/build not re-run (reported clean).

### Strengths
Server tests cover Accept-Language parsing, prompt directive, verdict derivation/invalid code -> null, disabled row retained. Client tests cover verdict from code vs prose, legacy fallback, advisor error/viewer/Escape, Analyze/Retry, language header. Legacy rows still render.

### Issues
Critical: none. Important: none.
Minor:
- DeploymentReviewModal/DriftAnalysisModal: when verdict code exists, label and the prose `suggested_action` (which repeats the verdict) both render; slightly redundant.
- No release-notes text supplied in the report for docs/revamp (controller ruling: text goes in report).
- Merge note: merge-tree vs feat/studio-v2 is clean. Merge vs feat/studio-v2-stepui auto-merges PipelineAssistantPanel.tsx cleanly (stepui only changes a className line); only conflict is docs/revamp/release_notes_pycaret4.md (controller, either order).

### Tests I ran
- `uv run --package pycaret-server pytest services/api/tests/test_llm.py -q`: 22 passed.
- Vitest (single-fork) on RunExplainerCard, FailureDebuggerCard, sharedUi.i18n, admin.i18n, settings.i18n: 15 failed / 16 passed on POL-X; the SAME 15 fail count on feat/studio-v2 itself (RunExplainerCard + FailureDebuggerCard "multiple elements" Explain/Diagnose, sharedUi.i18n, admin.i18n) = pre-existing, not POL-X. Set differs slightly: POL-X fails settings.i18n "API keys" ("read, write, predict" in ApiKeysScreen, untouched by POL-X) which passes on feat/studio-v2 because the integration branch changed DEFAULT_SCOPES after POL-X's base; stale-base artifact, resolves on merge. admin.i18n "members" passes on POL-X, fails on base.
- Lint errors in api/errors.ts and AlgorithmTuning.tsx: neither file is in the POL-X diff, so they are not introduced by it.
- Caveat: RunExplainerCard "fires explainRun" test (edited by POL-X for the pills label) fails identically on base for an unrelated duplicated-button reason, so its new assertion is unexercised. Worth re-checking after the controller fixes the pre-existing failures.

### Assessment
**Task quality:** Approved
**Reasoning:** All items implemented with real tests; server suite green; vitest failures are pre-existing or stale-base, none attributable to the change.

Must-fix: none.

APPROVE
