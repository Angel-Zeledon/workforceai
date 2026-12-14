# Design: Fairness (bias and fairness analysis)

Branch feat/studio-v2-fairness. Classification and regression models, holdout only.

## What
The user picks 1 to 5 protected attributes (sex, age band, region...; the column may or may not be a model input; numeric ages are banded automatically, other numeric columns go to quartiles, custom cut points allowed). The server scores the run's holdout (same split as the PDF report: `model_report.facts._split`, capped at 20k rows) and returns per attribute:
- per group: rows, real positive rate, selection rate, accuracy, TPR, FPR, precision (classification) or mean actual / mean predicted / mean error / MAE (regression);
- disparity measures: demographic parity difference and ratio (with a four-fifths flag), equal opportunity difference, equalized odds difference (max of TPR and FPR gap), error-rate gap; regression: bias gap (gap of mean signed error in units of the overall MAE) and error ratio (worst MAE / best MAE);
- a verdict per measure (ok / review / risk / unknown) with the thresholds returned in the payload and shown in the UI and PDF;
- warnings: groups under 30 rows are shown but never compared (no conclusions; fewer than two usable groups gives "no comparison"), groups under 100 rows "limited", protected column is a model input, proxies;
- proxies: other features associated with the group (Cramer's V bias-corrected for categories, correlation ratio eta for numbers; moderate >= 0.40, strong >= 0.60), with the feature's stored importance;
- a what-if for per-group thresholds (two classes with probabilities only): each group gets the cut-off at which it is selected as often as everybody today; reports gap and accuracy before/after, `applied: false`. Never applied by anything;
- mitigation hints (kinds, worded by web / PDF): remove proxies, drop the protected input, per-group thresholds (with a legality warning), collect more data, check labels, human review.

Thresholds (gap measures ok / review): parity diff 0.10 / 0.20; parity ratio >= 0.80 / 0.60; equal opportunity 0.10 / 0.20; equalized odds 0.10 / 0.20; error gap 0.05 / 0.10; bias gap 0.25 / 0.50; error ratio 1.25 / 1.50. TPR needs 10+ real positives per group, FPR 10+ real negatives.

## API
- `GET /runs/{run}/trials/{trial}/fairness` (viewer): `{task, target, analysis|null, candidates[], thresholds, min_group_rows, max_attributes, classes, default_positive_class}`.
- `POST` same path (editor; rate limit `rate_limit_fairness`, 20 per 600 s per user): body `{columns:[{column, bins?}] (1..5), positive_class?}`; computes, stores on the trial, returns the analysis. Replaces the previous one.
- New error codes (en+es): `fairness_not_available_for_task`, `fairness_column_cannot_be_the_target`, `fairness_unknown_class`; reuses `unknown_column_column`, `trial_has_no_stored_pipeline_artifact`.
- The existing `/cohorts` endpoint is untouched; the Equidad tab is the deeper view of the same idea.
- Demo accounts: allowed (a computation on their own model, no resource, no external effect).

## Data
`trials.fairness` JSON, nullable; migration `c5f1a8d3e7b2` on head `b3e7c1a9d5f2`, reversible, batch alter (SQLite + Postgres). Numbers in the PDF and MCP come only from this stored JSON.

## UI
New "Fairness / Equidad" tab on the model page (classification and regression only): attribute picker (sensitive-looking names marked), favourable-outcome select, group table, measure table with verdict pills and limits, proxy list, what-if note, mitigations, EU AI Act note; HelpTip on every term (ten new help entries).

## PDF
New section "Equidad entre grupos / Fairness between groups" (`model_report/text_fairness.py`), only when an analysis is stored, max 3 attributes, EU AI Act note included.

## MCP
`check_fairness(run_id, trial_id, columns, positive_class?)`, scope write (it stores the analysis), returns a compact summary. Not added to `explain_run` (that tool is strictly read-only on stored data).

## Open questions
- Thresholds are common screening defaults, not legal limits; owner may want them configurable per workspace.
- Disparity is computed against the best and worst group, not a chosen reference group.
