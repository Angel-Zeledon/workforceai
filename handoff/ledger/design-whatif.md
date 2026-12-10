# Design: What-if explorer

Branch feat/studio-v2-whatif (from production). Model page tab "What if / Y si" and the same panel on the deployment page. Classification and regression only; other types get a coded "not for this model type".

## Existing code reused
- Predict: `serving.conform_input` + `predict_typed` (same path as `POST /runs/{r}/trials/{t}/predict` and deployments).
- Holdout and split: `api/impact.py` (`_holdout_frame`, `_split`, `_load_pipe`, `_classes`), same seed and train size as Impact and the PDF.
- Access: trial = `_trial_access(..., "viewer")`; deployment = `_require_access` (workspace member) + `_key_workspace_mismatch` + active status, i.e. the same as predicting with it.
- Global importance (`trials.explain`) only orders features when a model has more than 80 inputs. It is global, so the per-row "top reasons" are new (occlusion, below).

## What
Server-side, stateless, no DB writes (no PredictionLog, no counters, nothing stored).
1. Meta: features with kind, observed range / choices, typical value, flags (protected, id-like, changeable), 40 holdout sample rows (with actual value), classes, target spread.
2. Predict: one row (picked or typed; missing features take the typical value) -> prediction, class probabilities, top 5 reasons. Reason = change of the score when that feature is replaced by its typical value (median / most common), one batch call. Score = probability of the predicted class (classification) or the value (regression).
3. Sensitivity: one feature, others fixed -> up to 40 points (numbers: min..max plus the current value; choices: up to 30), the ICE line.
4. Changes ("what would have to change"): 1-3 features the person marks, goal = a wanted class, or regression at_least / at_most / about a value. Deterministic bounded search: candidate values from observed quantiles + equal steps (41 points for 1 feature, 21 for 2, 9 for 3), every subset of the marked features, batches of 1000 rows, then the best 5 are refined toward the original value (two rounds of 16-point grids). Cost = sum of normalised distances (numbers: |delta| / observed range; choices: 0.5) + 0.1 per feature. Best per feature set, top 3. Caps: `whatif_search_seconds` (6 s), `whatif_search_max_evals` (20k rows); when hit the answer says `truncated`. Text in en and es per suggestion, structured values too.
5. Never changeable: the target, columns that are not model inputs, protected attributes (whole-word name list en+es: sex, gender, age, race, religion, nationality, disability, marital status, pregnancy, birth date...), id-like columns (id words, or nearly all-different text / counting integers), date columns. Asking for one is a 422 `whatif_feature_not_changeable` with the reason.

## API (prefix /api/v1; same four on both)
- `GET  /runs/{run}/trials/{trial}/whatif` and `/deployments/{id}/whatif`: meta.
- `POST .../whatif/predict` `{row, positive_class?}`.
- `POST .../whatif/sensitivity` `{row, feature, positive_class?}`.
- `POST .../whatif/changes` `{row, features[1..3], goal}`; goal `{"class": "yes"}` or `{"op": "at_least"|"at_most"|"about", "value": n, "tolerance"?: n}`.
- Scopes: read or predict key (read-only computation). Rate limits per user per 60 s: 240 (demo 60) for meta/predict/sensitivity, 20 (demo 6) for changes; settings `rate_limit_whatif*`. Row caps: 300 keys, strings 200 chars.
- New error codes (en+es): `whatif_not_available_for_task`, `whatif_needs_training_data`, `whatif_unknown_feature`, `whatif_bad_value`, `whatif_feature_not_changeable`, `whatif_changes_features_count`, `whatif_bad_goal`, `whatif_row_too_large`; reuses `trial_has_no_stored_pipeline_artifact`, `deployment_not_found`.
- Demo accounts: allowed (a computation on their own model), lower limits.

## UI
Tab "What if" on the trial page (after Predict) and on the deployment page (after Test): row picker (holdout sample or "typical row"), one control per feature (slider for numbers, select for choices) with a debounce of 350 ms, result card with prediction + probabilities + reasons, sensitivity chart (inline SVG line, the feature picked in a select), "What would have to change" panel (mark up to 3 changeable features, pick the goal, results in the page language). HelpTip on: what-if, reasons, typical value, sensitivity line, changeable features, protected columns. Light/dark, 375 px.

## Data model
None. Contexts (feature profile, samples) are cached in memory per (run, trial artifact) for 10 minutes, 8 entries.

## Open questions
- Reasons use "typical value" replacement, not SHAP: cheap and model-agnostic, but interactions are folded into one number.
- Search is per marked feature set; it does not move non-marked features even when that would be cheaper (by design).
- Public (anonymous) deployments do not get what-if: holdout rows are training data.
