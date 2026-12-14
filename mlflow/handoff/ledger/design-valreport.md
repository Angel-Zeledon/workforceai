# design-valreport — Model validation report + ongoing monitoring report (WAVE 10)

Branch `feat/studio-v2-valreport` (from int20 1a8672bb). Buyer: model-risk team / auditor of a bank, fintech, credit
cooperative or microfinance. Reference practice: SR 11-7 (independent validation, effective challenge, ongoing
monitoring, documentation), EU AI Act (credit scoring = high risk). Wording everywhere: "helps you produce the evidence
your regulator or auditor asks for". No claim of compliance with any regulator. No LLM anywhere in this feature.

## Problem
The model card documents a deployment; it does not *validate* it. A credit-risk validator needs the standard tests
(discrimination, calibration by band, rank ordering, stability PSI/CSI, segments, sensitivity), computed by the system
from the exact model version, written into a report with their own scope/conclusion text, frozen, and re-run on a
cadence once the model is live.

## What we build
**Record** `validation_reports` (one table, migration after f1a3c5e7b9d2):
`kind` validation | monitoring, `status` draft | final, `version` (per trial for validation, per deployment for
monitoring), run_id / trial_id / deployment_id / pipeline_id, `artifact_sha256` (Trial.sha256, else Pipeline.sha256, else
sha256 of the stored file), `texts` (scope, purpose, methodology_notes, limitations, assumptions, conclusion), `config`
(positive class, OOT data source, segment columns, thresholds, monitoring source), `results` (tests + sections),
`overall` light, `computed_at`, `finalized_at/by`, `content_sha256`.
Lifecycle: draft (edit texts/config, run tests any number of times) -> finalize (needs results + a conclusion) ->
immutable (PATCH/run/delete answer 409 `valreport_final_immutable`); `content_sha256` = sha256 of the canonical JSON of
everything the report says; reads return `integrity_ok`. A new version starts from a final one (`from_report_id`).
Monitoring reports are created final by the scheduler / "run now".

**Tests** (deterministic, server-side; binary classification = credit/fraud; regression supported with adapted tests;
multiclass refused with `valreport_needs_two_classes`). Samples: development = training split, holdout = the run's
holdout (same split as the model report; `time_holdout` split honoured when the snapshot has it), optional out-of-time
(OOT) labelled data source picked by the validator. Each test has a green/amber threshold (defaults written in the
report, validator may override per report); value beyond amber = red; not computable = grey with a reason code.

| key | measure | default green / amber |
|---|---|---|
| auc | ROC AUC (+ Gini = 2AUC-1) on holdout | >= 0.70 / >= 0.60 |
| ks | max(TPR-FPR), with the score at max separation | >= 0.30 / >= 0.20 |
| pr_auc_lift | PR-AUC / base rate (rare positives) | >= 2.0 / >= 1.2 |
| auc_drop | holdout AUC minus OOT AUC (monitoring: minus current AUC) | <= 0.05 / <= 0.10 |
| calibration | Hosmer-Lemeshow p-value over 10 score bands (+ binomial p per band) | >= 0.05 / >= 0.01 |
| calibration_ratio | abs(observed rate / mean predicted - 1) | <= 0.10 / <= 0.25 |
| rank_ordering | breaks of monotonic bad rate across score deciles | <= 0 / <= 1 |
| psi_score | PSI of the score, development vs comparison (OOT else holdout), dev deciles | < 0.10 / < 0.25 |
| csi_max | worst per-variable PSI (CSI) of the model inputs | < 0.10 / < 0.25 |
| segment_auc_min | lowest AUC of the chosen segments' groups (>= 50 rows, >= 5 of each class) | >= 0.70 / >= 0.60 |
| sensitivity_max | largest mean abs change of the score for +/-10% of a top numeric driver (top 5) | < 0.05 / < 0.10 |
| override_rate | (monitoring, when a human decision column exists) share where the person overrode the rule | <= 0.10 / <= 0.20 |
Regression: r2, rank_ordering (mean actual by predicted decile), calibration_ratio (mean pred vs mean actual),
psi_score (prediction), csi_max, segment_mae_ratio (worst group MAE / overall), sensitivity_max (relative to prediction sd).
Data summary per sample: rows, period (date column), target rate, missing rate per input, exclusions (rows without
target dropped, OOT rows missing).

**Report document** (JSON export + PDF via the model-report PDF writer, extended with tables and more pages):
cover (model, version, artifact hash, status, overall light, disclaimer), summary of tests with lights and thresholds,
scope & purpose (user), data, methodology (algorithm, inputs, hyperparameters from the trial, split, positive class,
user notes), performance, stability, calibration, rank ordering, segments, sensitivity, limitations & assumptions
(user), validator conclusion (user) + sign-off, appendix (thresholds, ids, content hash). en + es.

**Ongoing monitoring** (deployment): settings on a `ScheduledJob` kind `validation_monitor` (existing scheduler; cron
monthly `0 6 1 * *` / quarterly `0 6 1 1,4,7,10 *`). Source `outcomes` = actmon scored rows (score) + outcomes matched by
id (matured = outcome seen within the actmon window), score PSI on the last period, CSI from prediction-log samples of
the period; or `data_source` = a labelled data source scored with the deployed model (optional human decision column ->
override rate against the deployment's action rule). Produces a final monitoring report version; amber/red ->
`validation.monitoring` webhook + email to the deployment owner (drift-alert switch). Too little data -> grey tests,
report still stored (it says why).

**API** (tag `validation`): GET/POST `/runs/{run}/trials/{trial}/validation-reports` (list + options / create draft),
GET/POST `/deployments/{id}/validation-reports`, GET/PATCH/DELETE `/validation-reports/{id}`, POST `.../run`,
POST `.../finalize`, GET `.../report.pdf`, GET `.../report.json`, GET/PUT `/deployments/{id}/validation-monitoring`,
POST `/deployments/{id}/validation-monitoring/run`. Roles: viewer reads; editor writes drafts; workspace admin sets the
schedule / runs monitoring. Demo: schedule + run-now restricted. Rate limits: compute 10/10 min per user, exports
30/10 min. Caps: 20k rows per sample, 5 segment columns, 200 CSI columns, texts 8000 chars.
**MCP** read tools `list_validation_reports`, `get_validation_report`.
**UI**: trial page Validation tab gains "Validation report"; deployment gets a "Validation" tab (reports + monitoring
schedule). HelpTips on every term. Docs section "Model validation" (`model-validation/validation-report`).

## Not built / open
No approval gate tied to a final report (approvals exist separately); no LLM narrative; segment fairness stays in the
Fairness tab; time-holdout split reimplemented locally until evalfix's `runs/holdout.py` lands (note for integration);
PR-AUC computed locally (evalfix helper can replace it).
