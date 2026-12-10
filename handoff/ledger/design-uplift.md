# Design: Uplift ("who does the discount actually help")

Branch feat/studio-v2-uplift (from main 2b5700de). Market research Ola 4, row 4.

## What
From an experiment (a two-valued treatment column: got the action / did not; the run's target is the outcome) estimate the effect of the action per person, check it out of sample, and give a targeting list. Classification (one class as "good outcome") and regression (numeric outcome). No new dependency: sklearn only.

- Methods: T-learner (one model per arm) and S-learner (one model with the treatment as input; not with the linear model, which cannot differ per person). Models: HistGradientBoosting (default), random forest, linear.
- 3-fold cross-fitting: every row is scored by models that never saw it, so curves, deciles and the list are out-of-sample.
- Output: average effect with 95% interval; Qini and uplift curves (21 points) and Qini coefficient (area over random per person); ten equal groups by predicted uplift with observed uplift (treated minus control) per group, "too few" under 20 per arm; persuadables / neutral / do-not-disturb shares; top-N% targeting list (<= 200 rows, 6 columns, CSV in the UI) with observed uplift against the average; optional money (value per extra outcome, cost per contact) giving the best share to contact and profit per 1000 against contacting everyone; verdict clear / weak / none (top-N observed minus average > 1.64 se = clear); coded warnings. The web words everything from the numbers.

## Refusals (coded, en+es, HTTP 422 unless noted)
`uplift_treatment_not_two_groups` (no treated/control split), `uplift_treated_value_needed`, `uplift_unknown_treated_value`, `uplift_group_too_small` (< 100 rows in an arm), `uplift_groups_unbalanced` (smaller arm < 10%), `uplift_outcome_too_rare` (< 20 yes or no in an arm), `uplift_treatment_not_random` (features predict who was treated with AUC >= 0.85), `uplift_unknown_class`, `uplift_method_needs_another_model`, `uplift_no_features`, `uplift_not_available_for_task`, `uplift_treatment_cannot_be_the_target` (400). Reuses `unknown_column_column`. Softer: AUC >= 0.60 / 0.70 gives a review / risk "not random" warning; arms < 500 rows "small groups".

## API
- `GET /runs/{run}/uplift` (viewer): two-valued columns (with a guessed treated value), classes, limits.
- `POST /runs/{run}/uplift` (editor, rate limit `rate_limit_uplift` 10 per 600 s per user): body `{treatment, treated_value?, positive_class?, method, model, top_percent 1..50, value_per_outcome?, cost_per_contact?}`. Computes on the run's dataset (cap 50k rows by random sample, 100 feature columns), nothing stored.
- No migration, no data model change. Demo accounts: allowed like fairness (computation on their own data).

## UI
New "Who it helps / A quien le sirve" tab on the model page (classification, regression). Picker card, verdict banner, average effect, warnings, SVG Qini chart, decile table, money, targeting table + CSV, caveat. HelpTips: treatment, method, effect, Qini, groups of ten, persuadables.

## Not in this slice
X-learner / causal forest, explicit overlap plot, template "discount to who responds", A/B academy guide, MCP tool, Criteo public dataset check, storing results in the PDF.

## Open questions
- Thresholds (100 rows, 10% share, AUC 0.85) are screening defaults.
- Whether the tab belongs at run level (it only needs the run's dataset) rather than inside a model page.
