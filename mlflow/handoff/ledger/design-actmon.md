# design-actmon (BIZFIX H4 + H6), 2026-12-07

Branch feat/studio-v2-actmon (from INT19 bb5097d5). Smallest change that removes the wrong premises of
biz-audit-workflow H4 (the action rule lives only in the REST endpoint and dies on retrain) and H6
(monitoring only sees REST traffic, no real-outcome tracking, acted-on customers poison retraining).
Validation splits and model ranking are untouched (BIZFIX-EVAL owns H1/H5).

## H4: one action rule, every output, survives model changes

- Rule = `deployments.decision_rule` (JSON, no schema change). New optional keys:
  `mode` (`recommended` = the most profitable cut-off for the saved numbers, capacity included;
  `share` = the person chose their own cut-off, so we keep acting on the same share of cases),
  `recalibrated_at`, `previous_trial_id`, `previous_threshold`, `needs_review` (coded reason).
  Old rows (no `mode`) read as `recommended` when their threshold equals the saved recommendation,
  else `share`. Predict responses keep `decision_rule: {positive_class, threshold}` (unchanged).
- Applied in: REST predict (as before), public form (the deployment rule overrides the form's own
  cut-off and class; the form keeps its yes/no texts), batch files and scheduled lists (new columns
  `decision` yes/no and `rank` 1 = most likely; schedule filters can use `decision`),
  Sheets/Excel `=PREDECIR_DECISION()` / `=MLFLOW.PREDECIR_DECISION()` (cache max 10 min) reading `decision` from the response.
- Model change (retrain promotion, challenger promotion, rollback): `api.decision.recalibrate_rule`
  recomputes the cut-off on the NEW model's holdout with the SAME saved numbers (or keeps the saved
  decision of that model when it has one), saves it as that model's decision, updates the rule with
  `recalibrated_at` / `previous_*`. If it cannot be priced (no holdout, not yes/no) the rule stays,
  is not applied and carries `needs_review` (never silently dropped). The retrain decision's `action_notes.decision_rule`,
  the `deployment.decision_rule_recalibrated` webhook and the deployment card say what changed.
- CRM write-back: not in INT19 (shopconn branch); nothing to wire here (open question).
- Per-row reasons (motivo_1..3): not done (new feature; What-if engine per row is costly).

## H6: monitoring of how predictions are used

- Batch files and scheduled runs write one `prediction_logs` row each (`source` = batch|schedule, new
  nullable column; up to 1000 sampled rows, record-keeping rules and the daily byte budget apply) and
  run a drift check for that run right away against the training data. Minimum volume is clear and
  lower: a feature is scored when 1/n_ref + 1/n_cur <= 2/min_samples (same false-alarm level as
  500 vs 500; with a 5000-row training reference a run of about 265 rows is enough). REST checks
  ignore run logs and keep their old rules.
- Outcomes by business ID: new tables `scored_rows` (one row per scored business id of a batch or
  scheduled run: predicted, score, decision, control, trial) and `prediction_outcomes` (business id,
  value, observed_at). `POST /deployments/{id}/outcomes` (editor, 10k per call, rate limited);
  `GET /deployments/{id}/outcomes` = per list: scored, with outcome, real accuracy, and for lists with
  a decision the positive rate of acted / not acted / control. Outcome matching: first outcome
  observed after the scoring, within `window_days` (default 90).
  Business id: schedule `output.id_columns` (existing) or batch `id_column` (new option).
- Control group: schedule `output.control_pct` and batch `control_pct` (0-50, default 0). Rows the rule
  says yes to (or every listed row without a rule) are held out by a stable hash of deployment + id,
  so a customer stays in or out across runs; column `control` = 1 means "do not act".
- Retraining: rows whose id was acted on (decision yes, not control, last 365 days) are dropped from
  the retrain data when the data has that id column; never more than half the rows; the count is in
  the retrain decision's new `action_notes` JSON (`excluded_acted_rows` / `excluded_acted_rows_skipped`); the reason text is untouched (its patterns are anchored). Config `exclude_acted` (default true).
- Migration `f1a3c5e7b9d2`: prediction_logs.source, scored_rows, prediction_outcomes,
  retrain_decisions.action_notes. Reversible.

## Limits
1000 sampled rows per run log; 20 000 scored ids stored per run; 10 000 outcomes per call; 60 calls/min.

## Owner decisions (2026-12-07)
- Retention (churn template) lists: control group 10% by default (`default_control_pct` on the deployment, prefilled in the UI, explained, 0 allowed); others 0.
- Rollback / promotion never blocked; a held rule is sent as a webhook (`status: needs_review`) and shown on every deployment tab until a decision is saved for the new model or the rule is turned off.
- Retrain exclusion on by default, with a UI switch in the retraining settings.
