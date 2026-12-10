# task-evalfix report — BIZFIX-EVAL (H1, H5)

- **Worktree:** `C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/sv2-evalfix`
- **Branch:** `feat/studio-v2-evalfix`, from INT19 bb5097d5. Not pushed.
- **HEAD:** 813462ae (controller's offline `get_data` fix 6f8955b5 cherry-picked)
- **Design note:** `design-evalfix.md`.

**Status: submitted evalfix-py4 (targeted), awaiting the controller. evalfix-ci3 (ALL) still queued.** evalfix-py3 was stopped by the controller at 167/282 files (partial log `log-evalfix-py3-partial.txt`); the final full run on int20 covers the rest.

## evalfix-py3 triage (non-network failures)

Every candidate was traced against the base bb5097d5 / int20. None comes from this branch:

| Test | Cause | Mine? |
|---|---|---|
| `test_task17_tune_search` (2), `test_task30_optuna_tune` (3) | `get_data("juice")` NameResolutionError | No. Network; fixed by 813462ae (`datasets/juice.csv`). |
| `test_ts_point_metrics_without_intervals` (3 ERROR), `test_fold_int_override` (2 ERROR) | `get_data("airline")` NameResolutionError in a module fixture | No. Network; with 813462ae the failed download falls through to sktime `load_airline` (bundled). |
| `test_baseline_trial::test_explicit_dummy_and_baseline_have_distinct_artifacts` | baseline stored as `baseline-<hex>.pkl`, test expects `/baseline.pkl` | No. The `{safe}-{uuid hex}.pkl` naming is in base `orchestrator.py`; my orchestrator diff is only the calibrate branch. |
| `test_endpoint_names::test_lr_and_lr_auto_get_their_own_names_artifacts_and_answers` | prediction `model` block has extra `role`, `challenger_id` | No. `_answering_model` in base `api/deployments.py` adds them; this branch doesn't touch deployments.py (my challengers.py change only adds the verdict). |
| `test_steps_feature_names_contract[text_statistics-*]` | `text_a` in step names but not in output columns | No. This branch doesn't touch `pycaret/steps`; the date expansion is in `core/experiment.py` only. |
| `test_steps_sentence_embeddings` (2) | shape (4,2) vs (4,4); allowlist message wording | No. Same: steps untouched (likely the test image's text extras / base wording). |

- **evalfix-py4 (targeted, on 813462ae):** the 8 files above, to confirm the network ones pass offline and to record the pre-existing ones.


## First round (evalfix-py1 / evalfix-ci1) and the fixes

- **py1:** every file passed except engine `test_session26_compare.py` (9 failed). The container has no network and the test downloaded `juice.csv` / `boston.csv`. It now reads the repo's `datasets/` copies, with a fallback to the download. Commit 7d87edc2.
- **ci1, tsc (2 errors):** `TrialDetail.tsx` translates `trialKind.${kind}`, and the `calibrated` key was missing. I added `trialKind.calibrated` (en+es) and a chip style. Commit 7d87edc2.
- **ci1, vitest (1 failure):** `RunResults.test.tsx` "classification: Accuracy descending by default" still expected the pre-H5 default. It now expects AUC, with a separate Accuracy-fallback case. Commit 7d87edc2.
- ESLint passed in ci1.

## Findings, changes and commits

| Finding | Change | Commit | Tests |
|---|---|---|---|
| **H1:** dated data was always split at random | `fold_strategy: "time_holdout"` + `time_column` across the RunConfig, engine, SDK and MCP. The server recomputes the same cut, and holdout readers report `holdout_period`. Preflight suggests the time split and offers a fix. Validation UI with a HelpTip. | 73adb884 | engine `test_time_holdout.py`; api `test_time_holdout_api.py`; web `AlgorithmsStep.validation`, `preflight` |
| **H1, owner #2:** new pipelines should default to the time split | A new classification/regression pipeline with no validation block, on a dataset with a date column, is created with `time_holdout` on that column. Existing pipelines keep their split and get the suggestion. The settings explain it and offer "Use a random split instead". | 3eebf1d8 | api `test_time_holdout_api.py::test_a_new_pipeline_on_dated_data_tests_on_the_newest_rows`; web `AlgorithmsStep.validation.test.tsx` |
| **H1, owner #3:** the date must not feed the model as a raw value | Engine default path (no studio steps): date-like columns are expanded to year/month/day/day-of-week by the same transformer the studio path uses. The raw value is dropped, and a deployed pipeline expands dates itself. | c6da11f3 | engine `test_time_holdout.py::test_the_date_feeds_the_model_as_parts_never_as_a_raw_value` |
| **H5:** ranked by Accuracy | AUC is the classification default (engine, catalogue, server ranking, results page), with an Accuracy fallback | cb03c083, 7d87edc2 | engine `test_session26_compare.py`; api `test_run_ranking.py`; web `RunResults.test.tsx` |
| **H5, owner #4/#5:** tuning metric; rare class | When one of two classes is under 10% of the training rows, the engine adds `PR-AUC` (average precision of that class, `pycaret/core/imbalance.py`), ranks by it and tunes on it. Two balanced classes tune on AUC; multiclass keeps Accuracy. The server ranks by PR-AUC when present (a user-chosen metric wins). Retrain same-row scoring, retrain metric choice and snapshots support it. The results page says why it ranks by PR-AUC, and the tune dialog defaults to automatic and explains the rule. HelpTip `terms.pr_auc`, en+es. | 9dd50691 | engine `test_imbalance_metric.py`; api `test_run_ranking.py`, `test_retrain_same_holdout.py`; web `RunResults.test.tsx`, `TrialActionDialog.test.tsx` |
| **H5:** retrain compared a stale stored score | Both models are scored on the same holdout rows. If they can't be compared, the current model is kept. Default margin 1% relative. | cfdff352 | api `test_drift_alerts_retraining.py`, `test_retrain_same_holdout.py` |
| **H5, owner #1:** an explicit 0 margin | A margin saved as 0 keeps meaning "any improvement"; 1% relative applies only when no margin is given. An empty field in the web form asks for the default. Help copy updated. | f9109feb | api `test_drift_alerts_retraining.py::test_no_margin_reads_as_the_default_and_an_explicit_zero_is_kept`; web `RetrainingPanel.test.tsx` |
| **H5:** challengers compared different requests | The comparison uses only requests both models answered, with a `verdict` within a 1% margin. Promotion stays manual (owner #6). | 9189b46d | api `test_challengers.py`; web `ChallengersPanel.test.tsx` |
| **H5:** no calibration | `POST .../calibrate` (sigmoid/isotonic) adds a trial of kind `calibrated`. | f7993bfa | api `test_calibrate_action_api.py`; web `TrialActionDialog.test.tsx` |
| **Owner #7:** snapshot label | Shared run pages and the model report label `calibrated` | d5ac333e | api `test_calibrate_action_api.py::test_shared_snapshots_and_reports_name_the_calibrated_kind` |
| **H5:** no gains/lift | `GET .../gains` plus a "Who to act on first" card on the Curves tab | 4df3b9e8 | api `test_calibrate_action_api.py`; web `GainsSummary.test.tsx` |
| Release notes | Two entries in the Studio v2 block | c643ff5f, 16ca49a9 | — |

No migration. No new dependency. Action threshold/output plumbing and monitoring logic were not touched (ACTMON boundary).

## Checks

- `ast.parse` passes on all 41 changed `.py` files (bb5097d5...HEAD).
- No control characters in the added lines.
- Ruff check is clean on the touched files.

## Round 3 (controller answers on the class acted on and unsupervised dates)

- **3b004c50** — the class acted on:
  - Engine: `ClassificationExperiment(positive_class=...)` (RunConfig `setup_params.positive_class`, no new server key needed). `imbalance.rare_class(y, positive)`, `positive_code`, `focus_class`: PR-AUC ranks/tunes on the named class when it is under 10%; if the named class is common, AUC is used. Unknown class: `ConfigurationError` code `positive_class_unknown` (en+es in `errors.json`).
  - Server: `impact.default_positive` + `saved_positive` — impact, gains and the decision optimizer default to the trial's saved decision class, else the run's `positive_class`, else the rarer of two clearly uneven classes (<40%), else the second sorted label (old behaviour for near-even data, so existing tests keep `"yes"`). An explicit `?positive_class=` still wins. `same_holdout.metric_on(..., positive_class)` uses the run's setting for PR-AUC.
  - No new picker: the impact calculator's existing class select is the place to change it; the decision keeps the class it was saved with.
  - Clustering and anomaly: same `AutoFeaturePrep` date expansion (parts, raw dropped).
  - Tests: `test_imbalance_metric.py` (`test_the_class_the_user_acts_on_comes_first`, `test_positive_class_setting_drives_pr_auc_and_is_checked`), `test_time_holdout.py::test_unsupervised_dates_are_parts_too[clustering|anomaly]`, `test_calibrate_action_api.py::test_the_class_to_find_follows_the_choice_already_made`, `test_retrain_same_holdout.py::test_pr_auc_follows_the_runs_positive_class`.
- **47d5b53b** — release note entry.
- **evalfix-py3:** every `packages/engine/tests/test_*.py` (75) plus every `services/api/tests/test_*.py` (207), one file at a time as the script runs them.
- **evalfix-ci3:** ALL.

## Submitted (round 2, superseded by round 3)

- **evalfix-py2:**
  - Engine: `test_time_holdout`, `test_session26_compare`, `test_imbalance_metric`, `test_session25_tune`, `test_fold_groups`, `test_steps_autoprep`.
  - API: `test_time_holdout_api`, `test_run_preflight`, `test_run_ranking`, `test_drift_alerts_retraining`, `test_retrain_same_holdout`, `test_challengers`, `test_calibrate_action_api`, `test_run_shares`, `test_pipeline_specs_api`, `test_pipeline_specs_step_dtypes`, `test_error_codes`, `test_public_api`.
- **evalfix-ci2:** ALL.

## Risks to check in the round-2 results

- **Date expansion (engine default path):** any engine test that trains on a date-string column without studio steps now sees date parts instead of an ordinal category. Only the files listed above were resubmitted. A broader engine run (e.g. `test_e2e_oop.py`) would catch other datasets with date strings.
- **New-pipeline default:** API tests that create a classification/regression pipeline on a stored dataset with a date column will now get `time_holdout` unless they send a validation block.
- **Tuning metric:** two-class tuning without `optimize` now scores `roc_auc` instead of `accuracy`, so tuned params may differ in tests that assume an Accuracy search.
- **Engine checks:** the engine can't be imported locally (no jinja2, and installs are not allowed). The PR-AUC helpers and the server pieces were smoke-checked with plain Python; the full engine paths are verified only by py2.

## Owner decisions applied

1. An explicit 0 margin keeps meaning 0; 1% only when nothing is saved.
2. New pipelines with a date column default to the time split; existing ones get the suggestion.
3. The date never feeds the model as a raw value; only date parts.
4. Two-class tasks tune on AUC; multiclass keeps Accuracy.
5. A rare positive class (under 10%) ranks and tunes by PR-AUC, and the UI says so.
6. Challenger promotion stays manual.
7. "calibrated" is labelled in shared snapshots.
8. No gains class picker for now.

9. The class acted on (saved decision / `positive_class`) drives PR-AUC, gains and impact; minority class only as fallback; existing picker reused.
10. Clustering and anomaly get the same date expansion.

## Remaining open questions

- None from this stream. Next: read evalfix-py3 / evalfix-ci3, fix, resubmit as py4/ci4 until green.
