# Task WL5 report: lessons, evaluation and tuning

Branch `feat/studio-v2-wl5`, commit `d3a27f63`. 9 lessons written (status: complete, updated 2026-11-22), 8 new diagram components in `apps/learn/components/diagrams/`:
ErrorPenalty, ConfusionMatrix (used twice), RocCurve, PrecisionRecallCurve, CalibrationCurve, ParametersVsHyperparameters, SearchStrategy (variant grid/random/bayesian), SelectionBias.

Lessons: evaluation/{regression-metrics, classification-metrics, confusion-matrix, roc-auc, precision-recall-curves, calibration}, tuning/{hyperparameters, search-strategies, validation-overfitting}. Each has 3 quiz questions, a computed worked example (arithmetic double-checked by hand), 840-1050 words of body.

## Checks
No build (no node_modules in worktree; `npm run catalogs` could not run). Instead a script checked: frontmatter docs/prerequisites slugs exist, in-body links resolve, 3 quiz questions with valid answers, no forbidden words, no stray braces. All passed. Controller should run `npm run build && npm run catalogs` at integration (KaTeX formulas and the new diagrams are unbuilt).

## Code-vs-spec discrepancies
- The spec's calibration note mentions the CalibratedCV container. It exists in the engine but is not exposed in the app (no reference in services/api or apps/web), so the lesson says the app shows the Calibration plot but adds no calibration step.
- Run page "Tune" (Improve > Tune) is random search only (Search iterations + Optimize metric). Grid/Bayesian are set per algorithm card in Pipeline Studio (Tuning: None/Random/Grid/Bayesian). Bayesian needs optuna installed on the server.
- Limits taken from tuning_limits.py: random iterations 10 (1-200), tuning folds 5 (2-10), grid max 500, Bayesian trials 20 (1-200), timeout 600 s (10-3600).
- The UI has no explicit hold-out metric; hold-out is visible through Plots (confusion matrix etc.) and the Predict sample row. The validation-overfitting try-it asks the reader to compute accuracy from the confusion matrix. A hold-out KPI would be a nice product addition.
- Model card text says plots need a promoted run, but TrialDetail says no promote required; lessons say nothing about promotion.
- Leaderboard Recall/Prec./F1 are binary-average for 2 classes and weighted for more (from the metric containers); the lessons say so. The 70/30 hold-out default is taken from the cross-validation exemplar, not re-verified in code.
- Plot title in UI is "Precision–Recall" (en dash), and "Threshold sweep" (not "Threshold") - lessons use the UI names; the stub steps said "Threshold".

## Skipped
Nothing. Spanish files, nav and components untouched.
