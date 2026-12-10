# Task whatif report

Branch feat/studio-v2-whatif, worktree sv2-whatif, final commit fe4450fe. Design: design-whatif.md.

## Built
- API (`api/whatif.py`, `whatif/engine.py`, `whatif/columns.py`): GET meta, POST predict / sensitivity / changes, on `/runs/{r}/trials/{t}/whatif` and `/deployments/{id}/whatif`. No DB writes, no prediction log. Classification and regression; others get `whatif_not_available_for_task`.
- Reasons: occlusion (feature replaced by typical value), top 5. Sensitivity: ICE line, 40 points. Changes: deterministic bounded search over 1-3 marked features (grids from observed ranges, then refinement toward the original value), cap 6 s / 20k rows (`truncated` reported), en+es sentences per suggestion. Protected (en/es name list), id-like, target, non-input and date columns are refused (`whatif_feature_not_changeable`).
- Auth: run viewer (trials), workspace member + API-key workspace binding + active deployment (deployments); scopes read|predict. Rate limits per user: 240/min live, 20/min search, demo 60 / 6 (settings `rate_limit_whatif*`).
- UI: "What if / Y si" tab on the trial page and the deployment page (`components/whatif/`), sliders/selects with 350 ms debounce, result + reasons, sensitivity chart, changes panel, 6 HelpTips, en+es copy, 8 error codes en+es.

## Verification (VPS, committed HEAD)
- pytest: test_whatif_engine 35 passed; test_whatif_api 8 passed; test_error_codes 7 passed; test_public_api 641 passed (after moving the routes under the existing `runs` OpenAPI tag; first run had 1 failure on the tag description, fixed and rerun).
- vpsci ALL (whatif-ci4): tsc 0, eslint 0, vitest 210 files / 1903 tests passed (includes 9 new in WhatIfPanel.test.tsx + 6 in whatifLogic.test.ts). Earlier ci runs: ci1 had 1 failing new test (fixed), ci2/ci3 lost to VPS connection resets.
- Totals for my files: 43 pytest + 15 vitest.

## Not done / not verified
- No real-browser check at 375 px or dark mode (only tsc/eslint/vitest).
- Time cap behaviour under real load not measured; deterministic results hold only when not truncated.
- Public (anonymous) deployments get no what-if by design.

## Decisions for the owner
- Reasons are "typical value replacement", not SHAP.
- Search only moves the features the person marks.
- Protected-name list is a heuristic on column names; a protected column with an innocuous name is not caught.
