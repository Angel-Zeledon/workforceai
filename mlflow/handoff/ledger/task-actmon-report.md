# task-actmon report (BIZFIX H4 + H6), 2026-12-07

Branch `feat/studio-v2-actmon` (worktree sv2-actmon, from INT19 bb5097d5). Not pushed.
Design note: `design-actmon.md` (corrected: 20 000 scored ids per run, `action_notes`).

**Status: submitted actmon-py3 and actmon-ci3 (ALL) on 31375934, awaiting controller.** These follow the actmon-py2 / ci2 results below. `ast.parse` and a JSON parse were run on the changed files before submitting.

Results of actmon-py2 / ci2 (on e9ce80c0):
- py2: 18 of 19 files passed. 1 failure: `test_actmon_runs.py::test_batch_file_gets_the_rule_ids_control_group_and_its_own_drift_check` hit `KeyError: 'monitoring'`. A batch reports success first and then stores its monitoring summary (run log, scored ids, drift), so the test read it too early.
- ci2: TSC=0 and ESLINT=0. Vitest: 2 failed, 2224 passed. Two new HelpTip bodies were over the 320-character cap (en `excludeActed` 328, es `decisionRule` 341).

Fixed in 31375934: the tests now wait for the monitoring summary before reading it or the scored ids, and both HelpTip texts (en and es) are shortened to 250-264 characters. Product code is unchanged since py2, so py3 reruns only `test_actmon_runs.py` and `test_error_codes.py`; the other 17 files passed in py2.

## Commits
| Commit | Finding | What |
|---|---|---|
| 669dade6 | H4 | One action rule (`deployments.decision_rule`, JSON, no schema change) for REST, the public form (its cut-off wins; texts kept), Sheets/Excel `PREDECIR_DECISION` (cache at most 10 min old) and the kit formulas. `recalibrate_rule` runs on retrain promotion, challenger promotion and rollback. It uses the new model's own saved decision if there is one. Otherwise it prices the same numbers on the new model's holdout: `recommended` mode picks the most profitable cut-off, `share` mode keeps the same share of cases acted on. If it cannot do either, the rule is kept with `needs_review` and is not applied, so it is never dropped silently. Rollback now finds the real trial (before, it left `trial_id` stale and dropped the rule). New webhook `deployment.decision_rule_recalibrated`. Tests: `test_actmon_decision.py`, plus Sheets/Excel vitest fixtures and tests. |
| 03fdda68 | H6 | Batch files and scheduled lists get `decision` and `rank`. Each run writes a sampled run log (`prediction_logs.source`, up to 1000 rows; record keeping and the byte budget apply). Drift is checked per run against the training data (falls back to the first run log) with a lower minimum that the result states: `1/n_ref + 1/n_run <= 2/min_samples`, about 265 rows against 5000 training rows. A run below the minimum returns coded reason `drift_run_too_few_rows` with rows / needed / reference. Online checks ignore run logs. Business ids (batch `id_column`, schedule `id_columns`) go into `scored_rows`, up to 20 000 per run, hashed when record keeping hides or masks them. `POST/GET /deployments/{id}/outcomes` (editor+ / viewer; 10k per call; 60/min) matches the first outcome after scoring within 90 days. It reports real accuracy or MAE, and the acted / not acted / control rates per list. Optional `control_pct` (0-50; stable hash of deployment and id; column `control` = 1). Retrain data leaves out acted-on ids (decision yes, not control, last 365 days) when the data has the id column, never more than half the rows; this is recorded in the new `retrain_decisions.action_notes`. Config `exclude_acted` defaults to true. Retention pruning covers the new tables. Migration `f1a3c5e7b9d2` (down: `e8b2d4f6a1c3`) is reversible and has a round-trip test. New coded errors `outcomes_required`, `too_many_outcomes`, `outcome_invalid`, `outcome_in_the_future` (en+es). Tests: `test_actmon_outcomes.py`, `test_actmon_runs.py`. |
| 3e717969 | H6 | Time-series retrains never drop acted-on rows. |
| b080ab6c | web | Decision card: "one rule everywhere" text, recalculated notice (before → after, how), needs-review warning. Monitor tab: Real results card (outcomes CSV upload in chunks, per-list results). Batch panel and schedule wizard: id column and control group. Retrain log: rows left out and the rule change. Sheets tab: decision formulas. Webhooks list: the new event. HelpTips: decisionRule, controlGroup, realResults. en+es. Vitest: outcomes helpers, schedule control_pct, Sheets/Excel PREDECIR_DECISION. |
| 87057495 | H4/H6 (controller answers) | The churn use-case template (now v3) sets `control_pct=10`. Deployments built from it (lineage: run → pipeline spec → dataset → data source `sample_name`, or the run snapshot's `data_source_id`) report `default_control_pct` 10; all others report 0. The API never applies it on its own. The `deployment.decision_rule_recalibrated` payload now has `status` (`needs_review` when the rule is held) and `needs_review_code`. Saving a decision for the model the deployment now serves confirms a held rule. Rollback and promotion are never blocked. Tests were added to `test_actmon_decision.py`. |
| e9ce80c0 | web + docs (controller answers) | A banner sits at the top of every deployment tab while the rule needs review. It has two actions: "Set the cut-off for this model" (opens the Impact tab) and "Turn the rule off". The batch panel and new schedules start at the suggested control group and explain why for retention models; 0 is allowed. Retraining settings get a "Leave out customers you acted on" switch (on by default) with a HelpTip. Vitest covers `RuleReviewBanner`; the `RetrainingPanel` test now expects `exclude_acted`. |
| 31375934 | tests/web | Fixes the py2 / ci2 failures: waits for the monitoring summary in tests; shorter help texts. |
| ce953555 | docs | New page `monitoring/real-results` (en+es, in the nav). Sections added to batch, scheduled, Sheets/Excel, drift (per-run checks and minimum) and retraining docs. |

## Submitted
- actmon-py2 (supersedes py1): test_use_case_templates, test_use_case_cases, test_error_codes, test_actmon_decision, test_actmon_outcomes, test_actmon_runs, test_decision_api, test_batch_predictions, test_pred_schedules, test_challengers, test_drift_alerts_retraining, test_drift_alert_idempotent_open, test_sheets_integration, test_public_forms, test_compliance, test_webhooks_events, test_session24, test_external_deployments, test_deploy_input_types.
- actmon-ci2: ALL (supersedes ci1).
- actmon-py3: test_actmon_runs, test_error_codes. actmon-ci3: ALL (both on 31375934).

## Not done / not verified
- CRM write-back is not wired: shopconn is not in INT19. Once it lands, it should call `apply_rule_frame` and `record_run`.
- Per-row reasons (motivo_1..3) not done; that is a new feature.
- There is no customer pack in INT19, so its churn lists are not covered. When it lands, it should take `default_control_pct` from the same lineage, or set `control_pct` 10 on the schedules it creates.
- No end-to-end test for the challenger-promote, retrain-promote or rollback hooks themselves. `recalibrate_rule` is covered directly. Existing challenger, retraining and rollback tests check that those paths still work.
- The new migration downgrade has only been tested on SQLite.
- Release notes are not updated: CLAUDE.md forbids edits under `docs/revamp/`.
- Small training sets (< ~600 rows) can never meet the per-run drift minimum against their own reference. The result says so with the number of rows needed.

## Owner decisions applied (controller, 2026-12-07)
1. Retention/churn lists start with a 10% control group: the churn template plus the UI explanation, and 0 is allowed. Other templates stay at 0.
2. Rollback and promotion are not blocked. A held rule is sent as a webhook (`status: needs_review`) and shown on every tab until it is re-confirmed (a decision saved for the new model) or turned off.
3. Retraining exclusion stays on by default, with a UI switch and a HelpTip.
