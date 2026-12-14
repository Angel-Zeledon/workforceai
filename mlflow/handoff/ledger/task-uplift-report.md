# Task report: uplift ("who does the discount actually help")

Branch feat/studio-v2-uplift (from main 2b5700de). Design: design-uplift.md.

## Built
- API `GET/POST /runs/{run}/uplift` (services/api/pycaret_server/api/uplift.py, uplift/engine.py): T-learner and S-learner on sklearn models (gradient boosting, random forest, linear), 3-fold cross-fitting (all numbers out of sample), average effect with 95% interval, uplift and Qini curves, Qini coefficient, ten groups with observed vs predicted effect, persuadable / neutral / do-not-disturb shares, top-N% targeting list (CSV in UI), optional profit per 1000 from value and cost, verdict clear/weak/none, coded warnings. Nothing stored, no migration. Editor role, rate limit `rate_limit_uplift` (10 per 600 s per user).
- 11 new coded refusals en+es: not two groups, treated value needed/unknown, group under 100 rows, smaller group under 10%, outcome too rare, treatment not random (AUC >= 0.85), unknown class, method/model mismatch, no features, task, treatment = target.
- Web: "Who it helps / A quien le sirve" tab on the model page (classification, regression), en+es, 6 HelpTips, SVG Qini chart, decile table, targeting table + CSV.
- Tests: services/api/tests/test_uplift.py (12), UpliftPanel.test.tsx (3).

## Verification (VPS)
- uplift-py1 (commit 537a16ba code, Python unchanged since): test_uplift 12 passed, test_error_codes 7 passed.
- uplift-ci1 (e25585f7): eslint 0, vitest 2074 passed, tsc 2 errors (TS18048 in UpliftPanel). Fixed in 8e62d735.
- uplift-ci2 (ALL, 8e62d735): submitted, result not read by me (no polling per instructions); controller to read the log. Python was not re-run after the fix (no Python changed since py1).

## Not done / not verified
No docs page (neighbour features have none), no MCP tool, no X-learner/causal forest, no template or A/B academy guide, no Criteo dataset check, no browser check at 375 px / dark, no Postgres concern (no migration).

## Decisions for the owner
- Thresholds (100 rows per arm, 10% smaller share, 20 events, AUC 0.60/0.70 warn, 0.85 refuse) are screening defaults.
- Tab lives on the model page like fairness; it only needs the run dataset, could move to run level.
- Commit trailers follow brief-common (Opus 5.5).

## Review fixes (after task-uplift-review.md)
- MUST: targeting CSV now defuses formulas (text cells starting with = + - @ tab CR get a leading single quote, as FORMULA_PREFIXES in pred_schedules/output.py; numbers untouched). Moved to components/uplift/upliftCsv.ts, vitest "targeting CSV" added.
- SHOULD: one uplift fit at a time per workspace (in-process set; second request gets 429 `uplift_busy`, en+es). Per process only: with several API workers the cap is per worker. Test added in test_uplift.py.
- Verification: uplift-ci2 (8e62d735) green: tsc 0, eslint 0, vitest 2074. Commit after review fixes: submitted uplift-ci3 (ALL) and uplift-py2 (test_uplift, test_error_codes); results not read by me (no polling).
