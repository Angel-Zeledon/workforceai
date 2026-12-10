# Task RECIPES report (engine + API, no web)

Worktree `.worktrees/sv2-recipes`, branch `feat/studio-v2-recipes` (merged with `feat/studio-v2` f82c946c; no JSON conflicts). Nothing pushed.

## A. Correct evaluation

For runs with Studio steps (`custom_preprocessing`), cross-validation, tuning (grid / random / optuna), bag / boost, blend, stack and calibration refit the whole recipe plus model in every fold on the raw training rows (`pycaret/core/recipe_cv.py`, `CachedRecipe`: one fit per set of rows, shared by every candidate of a search, never saved). The saved artifact is still recipe + model, raw columns in, original labels out. Time series is unchanged.

CV mean before (`2e1f3ac2`, recipe fitted once on all training rows) vs after (5 folds, `n_jobs=1`, seed 0):

| Dataset / pipeline | Metric | Before | After |
|---|---|---|---|
| breast_cancer + noise category, target encoding + feature selection, lr | AUC | 0.9918 | 0.9918 |
| wine + 150 pure-noise columns, feature selection, lr | Accuracy | 0.9197 | 0.9033 |
| diabetes + noise category, target encoding + standard scaler, ridge | R2 | 0.4987 | 0.4965 |
| 200 pure-noise columns, feature selection, lr (leak test) | AUC | 0.7052 | 0.5120 |
| noise category (60 levels), target encoding, rf (leak test) | AUC | 0.639 | 0.517 |

Real signal barely moves; noise stops looking predictive. Scripts: scratchpad `cv_compare.py`, `noise.py`, `te.py`.

## B. Recipes

Engine:
- `pycaret/api/traits.py`: `algorithm_traits(task, model_id)` -> `scale_sensitive, tree_based, needs_non_negative, handles_categorical_natively, handles_missing_natively, reason`. Reason codes: `distance_based, margin_based, gradient_based, regularised, tree_splits, scale_free, non_negative_input, not_assessed`. Derived from the estimator's module (no manual list); `ModelCard.traits` carries it (`list_models` / catalogue).
- `pycaret/steps/recipes.py`: `resolve_recipe(task, model_id, steps, recipe, variants)`; internal steps `_auto_scale` / `_auto_non_negative` (not valid in a user spec: `step_unknown_type`), appended by the compiler after the automatic preparation. Auto: scale-sensitive model gets StandardScaler on numeric non-binary columns the base did not scale (derived date parts included, one-hot / 0-1 columns, PCA outputs and user-scaled columns excluded); tree model drops pure scaling steps (standard, minmax, robust, maxabs, power, quantile) unless a later step depends on them; non-negative models get a shift+clip; nothing else is touched. Time series always base.
- `describe_fitted(pipeline, steps)` and `feature_sources(pipeline, columns)` describe what was applied and which original columns each model feature comes from.

API (additive JSON, no migration):
- Spec stores variants inside `model_selection_json["recipe_variants"]`; the API takes/returns them as top-level `recipe_variants` (and mirrors them in `model_selection`).
- Dispatch: when any entry has a non-base recipe, `plan_params.trial_entries` lists one item per trial; each trial job gets its own `pipeline_spec_steps` (the resolved steps) and `recipe`. Specs without `recipe` behave exactly as before (no `trial_entries`).
- Trial name = model id for base, `<id>@auto`, `<id>@<variant_id>` otherwise (so the same algorithm can appear twice). Time series: no suffix.
- Tuned trials, tune / ensemble follow-ons and ensembles keep each member's recipe (the saved member pipeline carries it; the description is copied / aggregated). Retraining dispatches the same spec, so recipes are kept.

## JSON contract for the web

Spec create / update / response (`POST /projects/{id}/pipeline-specs`, `PATCH /pipeline-specs/{id}`, responses):
```json
{
  "steps": [...],
  "model_selection": {
    "models": [
      {"id": "knn", "mode": "auto", "params": {}, "recipe": {"mode": "auto"}},
      {"id": "knn", "mode": "auto", "params": {}, "recipe": {"mode": "base"}},
      {"id": "lr",  "mode": "auto", "params": {}, "recipe": {"mode": "custom", "variant_id": "robust"}}
    ]
  },
  "recipe_variants": [
    {"id": "robust", "name": "Robust scaling", "steps": [ /* same shape and validation as spec.steps */ ]}
  ]
}
```
- `recipe` optional; absent or `{"mode":"base"}` = base steps (existing behaviour). New pipelines created by the web should send `{"mode":"auto"}`.
- Identity of an entry: `(id, recipe mode, variant_id)`; the same algorithm may be listed again with another recipe; an identical pair is 422 `model_model_id_is_listed_more_than`.
- `PATCH`: `recipe_variants: null` (omitted) keeps the saved ones, a list replaces them, `[]` removes them. A new `model_selection` without variants keeps the saved variants.
- Variant `id`: 1-40 chars `[A-Za-z0-9_-]`, unique, max 12 variants, `name` 1-64 chars. Step errors carry the usual step code and `params.variant_id`.
- 422 codes (all with en/es strings): `recipe_must_be_object`, `recipe_mode_invalid`, `recipe_variant_not_found`, `recipe_variants_must_be_list`, `recipe_variants_too_many`, `recipe_variant_id_invalid`, `recipe_variant_id_duplicate`, `recipe_variant_name_invalid`, `recipe_variant_steps_invalid`.

Catalogue: every model card has `traits`:
```json
{"scale_sensitive": true, "tree_based": false, "needs_non_negative": false,
 "handles_categorical_natively": false, "handles_missing_natively": false,
 "reason": "distance_based"}
```

Trial (`GET /runs/{id}/trials`, trial detail) has `recipe` on every trial (old trials: base with the run's steps):
```json
{
  "mode": "auto",                  // base | auto | custom | members (ensembles with different recipes)
  "variant_id": null,              // set for custom
  "name": "Automatic",             // "Base", "Automatic", the variant's name, or a text for members
  "steps": [ ... ],                // the steps this model trained with; auto adds {"type": "_auto_scale", "params": {"exclude": [...]}} or {"type": "_auto_non_negative"}
  "notes": [{"code": "recipe_scaling_added", "params": {"reason": "distance_based"}}],
  "applied": [{"kind": "fill_missing|step|auto_prepare|auto_scale|auto_non_negative", ...}],  // optional, what was fitted
  "members": [{"trial_id": "...", "name": "...", "recipe": {...}}]                             // ensembles only
}
```
Note codes: `recipe_scaling_added {reason}`, `recipe_scaling_dropped {steps: [ids]}`, `recipe_non_negative_added {reason}`, `recipe_base_used {}`. Trial names: `knn`, `knn@auto`, `lr@robust`. `_auto_*` steps are display-only; they are rejected if sent in a spec.

Validate (`POST /pipeline-specs/{id}/validate`): body `{available_columns, recipe_variants?}` (default: the saved variants); errors gain `variant_id`.

Preview (`POST /pipeline-specs/{id}/preview-step`): body adds optional `recipe: {mode, variant_id?}`, `model_id`, `recipe_variants`. With `recipe` the candidate `step_id` is looked up in the steps that model would train with (a variant's own list, or the base steps adapted for `model_id`); response adds `recipe_notes: [{code, params}]`. Without `recipe` it behaves as before (pass a variant's steps as `steps` to preview inside a variant).

## Tests

- Engine: `test_recipe_cv.py` (23: leak tests for feature selection and target encoding, per-fold refits, tuning, bag/boost, blend / stack / calibrate / finalize with different recipes), `test_recipes.py` (29: traits, auto per family, custom, compile, describe, feature sources).
- API: `test_recipes_api.py` (7): old specs unchanged, variants validation / round trip / update, same algorithm twice, validate, end-to-end (base / auto / custom trials on iris, notes and `applied`, predict on raw rows for every variant, blend of different recipes, retraining keeps recipes), tuned trial keeps its recipe.
- `test_error_codes.py` passes (added en / es strings for my codes and for four engine codes that had none: `data_no_usable_features`, `model_no_cluster_separation`, `model_params_rejected`, `step_needs_target`). Ruff clean on touched files.

## Not done / notes

- The preview-step recipe path is implemented but has no test (needs a CSV data source fixture).
- `recipe_variants` for time-series specs are accepted and stored but ignored (forecasting always trains on base).
- The "search" plan (variant x model grid) does not take recipes.

## Fix round (branch feat/studio-v2-recfix)

Merged feat/studio-v2-int4 (locale JSON keep both by key; artifact file fix kept).

Must-fix:
1. Same algorithm twice -> distinct artifact: came with the int4 merge (`<safe>-<uuid>.pkl`); test `test_same_algorithm_twice_keeps_one_artifact_each` (distinct stored_path and sha256, each pipeline predicts, auto one has AutoScaler).
2. `trial_entries` only with a server-built path: `dispatch_run` takes `pipeline_spec` or new `recipe_source` (steps + variants from an old run snapshot); otherwise 422 `run_param_not_allowed` (name trial_entries); bad shape 422 `run_trial_entries_invalid`. Worker retrain (`_handle_retrain`) now replays the trial's recipe via `recipe_source` (create plan honours entries). Scheduler `run_retrain` loads `spec.pipeline_spec_id` when given; without it trial_entries is refused (recorded in last_error), never silently base.
3. Variant ids `auto`/`base` rejected (`recipe_variant_id_reserved`); non-string `variant_id` in an entry gives `recipe_variant_not_found` (no TypeError). en+es.

Should-fix: ONNX converters for AutoScaler / NonNegativeShift (Mul+Add(+Relu)); worker cache budget 48 MB, keeps 1; Poisson/Gamma removed from needs_non_negative; steps per variant capped at 40 (`recipe_variant_too_many_steps`); trial detail has `recipe`; download names use trial name; web sends `recipe_variants: []` to clear. cv_folds_failed and recipe_* notes: surfaced by int4 (`_notes`, errors.json) and `recipes.applied.notes` (already en+es). Renamed error key `recipe_variants_too_many` -> `recipe_variants_over_limit` (the es/en catalogue test treats `_many` suffix as a plural form).
Web: RecipeChip hook moved to useRecipeLabel.ts (eslint), studio tests follow the default auto recipe.
