# task-fairness2 report (WAVE10-FAIRNESS2)

Branch feat/studio-v2-fairness2, commit 14375d6c, base int20 1a8672bb. Design: design-fairness2.md.

## Already existed (kept, not rebuilt)
Group table and parity verdicts, proxies, what-if, age bands, PDF section, MCP check_fairness.

## Built
- (a) Decision-level fairness: approval rate, AIR with four-fifths flag, approval difference, FNR/TPR/FPR per group, equal opportunity difference. Wilson/Newcombe/log-ratio CIs; min group 30 rows, error cell 10; statuses flag / inconclusive / ok / insufficient. Cut-off from explicit value, deployment rule, saved decision, or model default.
- (b) Age bands, any category, user-defined groups (API only; no UI). Test-only columns from a separate uploaded data source joined by id after scoring, never in the model frame; refusals for duplicate ids, name clash, missing columns; low match-rate warning.
- (c) ScheduledJob kind fairness_check, FairnessCheck table, history, alert on new flags via webhook fairness.flag and email hook. Monitor card in the Fairness tab.
- (d) Stable summary mymlflow.fairness.summary v1 (GET .../fairness/summary, MCP get_fairness_summary), schema in the design note and docs.
- (e) Mitigations are advisory text only.
- REST tag "fairness" registered; migration d3a5c7e9b1f2 (after f1a3c5e7b9d2); en+es UI, help, error codes; docs page model-validation/fairness-at-the-decision (new "Model validation" nav section, en+es); tests test_fairness_decision.py, FairnessDecisionPanel.test.tsx, MCP test.

## Verification
Runs fairness2-py1 / fairness2-ci1 were CANCELLED by owner decision (tests at the end). Nothing is submitted. Python files ast-parsed locally; JSON locale files validated. Nothing executed locally (tests run on the VPS only).

## Not verified / notes
- Backend, vitest, typecheck and site build never run; expect possible small fixes from CI.
- Release-notes entry in docs/revamp not added (CLAUDE.md forbids editing docs/revamp without approval).
- The MCP package tests may not run on the VPS.

## Owner decisions
Default limits (0.80, 10 points, 30 rows), daily interval, 80% match-rate warning; none open.

## Round 2 (controller follow-ups, commit 29391996)
- Custom-group UI (CustomGroupsEditor in the Fairness tab) with group-size preview via POST .../fairness/groups-preview; en+es; vitest and pytest added; monitor keeps only groups built on test-only columns.
- Schedules page lists, pauses, runs and deletes the fairness_check kind (label en/es, deployment target); not offered in the new-schedule form (created from the Fairness tab). No per-kind icons exist on that page. Test added in automation.behaviour.test.tsx.
- Checks done: ast.parse of Python, JSON validity of locale files. Not run: pytest, vitest, typecheck, lint, site build (deferred to the end-of-project test pass).
