## Task 19: Explainability and overfitting signal (engine + API)

**Do:** At trial finalisation compute and store, per trial: (a) model-agnostic
permutation feature importance on the holdout (sklearn
`permutation_importance`, `n_repeats=5`, seeded, capped at 5 000 holdout rows
sampled deterministically), reported on the *original input columns* (before
transforms); (b) SHAP summary values for tree models only when the optional
`shap` package is installed (skip silently otherwise); (c) an overfitting
signal: the primary metric on train vs holdout; flag `overfit=true` when, for
metrics bounded in [0, 1] where higher is better, train − holdout > 0.10, and
for error metrics (lower is better), holdout > 1.2 × train. Expose
`GET /trials/{id}/explain` → `{importance: [{column, mean, std}], shap?:
[...], overfit: {metric, train, holdout, flagged}}`. Tests on a synthetic
dataset where one column is the signal and the rest are noise (signal column
ranks first); overfit flag on a deep unpruned tree vs not on a linear model.

