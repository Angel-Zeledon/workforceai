# Certbank answer audit: foundations bank (64 questions)

Bank: `.worktrees/sv2-certbank/services/api/pycaret_server/academy/courses/foundations/questions.yaml` (f043797f).
Ground truth: `.worktrees/studio-v2` (e8b598ae), plus a read of the `feat/studio-v2-bf2` diff for the BF2 flags.
Method: reading only, no test runs. The author's `# verified:` comments were not trusted; every app answer was re-derived from code/i18n.
Paths below are relative to `.worktrees/studio-v2` unless stated. "i18n" = `apps/web/src/i18n/locales/{en,es}`.

## Counts

| Verdict | Count | Ids |
|---|---|---|
| OK | 49 | all others |
| FIX | 13 | pipe-04, pipe-08, pipe-09, pipe-10, train-03, train-08, train-10, train-11, nav-09, mon-08, mon-09, mon-12, deploy-10 |
| REWRITE | 2 | data-04, train-02 |

No question has two correct answers by the code, except the soft case noted in pipe-04. Two of the 64 have a marked answer that the current app contradicts or cannot show (data-04, train-02).

## Findings (only non-OK rows; OK rows listed after)

| id | verdict | problem | evidence | suggested fix |
|---|---|---|---|---|
| data-04 | REWRITE | Marked answer is false: Excel/Parquet/JSON uploads are converted to `csv_upload`, so they DO appear in the New pipeline dataset list. No option is correct. The course note (data/add-a-dataset) repeats the same false claim. | `services/api/pycaret_server/api/data_sources.py:351-352` ("upload Excel / Parquet / JSON"), `:486` (`upload_excel`: "the chosen sheet becomes a csv_upload"), `:524`, `:562` (parquet/json "converted to a csv_upload"); `apps/web/src/pages/PipelineStudioList.tsx:248` filters only `kind === 'csv_upload'`. | Drop the question or ask the true variant: "Which data source does NOT appear in New pipeline?" with the correct answer "a table from a connected database (kind other than csv_upload)" (full account only, so not demo-observable). Also fix the lesson note. |
| train-02 | REWRITE | In the normal app flow the table caption does NOT name a metric: it reads "ranked by engine". The Pipeline wizard has no primary-metric control, so `model_selection.sort` and `plan_params.sort` are unset, and any run with server-stamped trial ranks resolves to `server-rank`. The marked answer ("the caption names the ranking metric") is therefore wrong for most runs a candidate will see. The lesson also says the caption reads e.g. `ranked by Accuracy`, which is stale. | `apps/web/src/pages/runResults.helpers.ts:135-157` (`server-rank` returns `metric: null` before the default branch); `apps/web/src/pages/RunResults.tsx:339-344` (`rankedBy` vs `rankedByEngine`); `useRunResults.ts:131-138`; `services/api/pycaret_server/runs/orchestrator.py:1520-1530` (ranks always stamped); no sort control: `AlgorithmsStep.helpers.ts:69` only preserves a pre-existing `sort`. i18n `runs.json:520-521`. | Either fix the app (caption should name the effective metric, see app bug 3) and then keep the question, or rewrite to something true today: "The table is sorted by the engine's ranking; clicking a column header re-sorts it" (lesson step 4). |
| pipe-04 | FIX | Says "on the Pipeline Studio canvas": the canvas/config panel was replaced by the step rail and wizard (`RecipeRail`, `StepWizard`). The wrong option (scale first, then impute) is not an error in the app (sklearn scalers pass NaN through; BF1 also auto-handles null columns), so "must be ordered" is a convention, not an enforced rule. | `apps/web/src/pages/PipelineStudio.tsx:554-575` (`RecipeRail`), `:577-` (`StepWizard`); i18n `studio.json:"rail"`, `"wizard"`. | Reword "canvas" to "recipe (the list of steps)". Ask "which order is recommended, and why": imputation first so the scaler's statistics are not computed on gaps and the filled values are scaled with the rest. Keep options. |
| pipe-08 | FIX | "change a step and select Save" is ambiguous in the new wizard: the wizard's last button is "Save step" (`wizard.save`), which only edits the local recipe; a new version is created only by the header Save. Learners can read "Save" as the wizard button. | i18n `studio.json:218` (`"save": "Save step"`); `PipelineStudio.tsx:467-469` (header Save, disabled until dirty); `api/pipeline_specs.py:632-641,696-706` (PATCH inserts `latest+1`). | "...change a step, finish the step editor, then select Save in the editor header." (ES: "Guardar en la cabecera del editor"). Answer unchanged. |
| pipe-09 | FIX | EN option says "K-fold by groups", the UI label is "Group k-fold" (ES UI is "K-fold por grupos", so only EN diverges). Same for the distractor "Stratified K-fold by groups" (UI: "Stratified group k-fold"). Answer logic (regression = kfold + groupkfold) is correct. | `api/cv_settings.py:28-31`; `ValidationSettings.helpers.ts:10-13`; i18n `en/experiments.json:141-145`, `es/experiments.json:141-145`. | Use "K-fold and Group k-fold" / "Stratified k-fold and Stratified group k-fold" in EN; ES already matches. |
| pipe-10 | FIX | Two problems: (a) "Recommendations above the canvas" is wrong now: the card sits below the step rail, beside the Pipeline assistant; (b) the Pipeline assistant panel next to it IS an LLM that reads the profile, so distractor 1 ("a language model reads your column names") describes a real adjacent feature and a learner can fairly doubt the answer. | `PipelineStudio.tsx:554` (rail first), `:628-650` (`PipelineAssistantPanel` then `RecommendationsPanel` in a grid below); `RecommendationsPanel.tsx:1-25` (rule-based). i18n `studio.json:"assistant"`. | "The Recommendations card in Pipeline Studio (not the Pipeline assistant) is produced by...". Drop "above the canvas". Keep the answer. |
| train-03 | FIX | "A dummy model that always predicts the most common class" is only true for classification. For regression the baseline is `DummyRegressor` (predicts the mean). The question does not say classification. | `packages/engine/pycaret/containers/models/classification.py:1460-1480` (`DummyClassifier`, strategy `prior`); `containers/models/regression.py:1828-1844`; i18n `runs.json:400` ("Dummy reference model, never ranked"). | Add "in a classification run", or rephrase the right option to "A dummy reference model that predicts a constant (the most common class, or the average for regression) and is never ranked". |
| train-08 | FIX | The engine default is correct (`R2` regression), but the question's premise ("start a run without choosing a primary metric") cannot be reproduced: there is no metric chooser in the Pipeline wizard, and the leaderboard shows "ranked by engine", not "R2" (see train-02). Unobservable fact, not learnable from the lessons. | `packages/engine/pycaret/core/supervised.py:267-269`; `runResults.helpers.ts:148` (server-rank wins before the R2 default); `RunResults.tsx:339-344`. | Keep only if the app caption is fixed to name the metric (app bug 3). Otherwise replace it, or ask in the Tune dialog context ("Optimize metric: engine default"). |
| train-10 | FIX | (a) Number format: UI prints 4 decimals ("0.0120"; ES "0,0120"), the stem quotes "0.012" and ES keeps a dot. (b) The UI label assumes higher-is-better: it uses the FIRST numeric metric on the ensemble and `ownScore >= bestBase`, so for a lower-is-better first metric (e.g. MAE) "Trails best base" is shown when the blend is actually better. The marked answer "scores worse than the best model it combines" is only true for a higher-is-better metric; the stem names no metric. (c) ES: "Queda detrás del mejor modelo base por 0.012" (UI: `trailsBest` with comma decimal). | `apps/web/src/pages/TrialDetail.tsx:2443-2447` (first numeric key), `:2462-2466` (`bestBase` = max, `winning = ownScore >= bestBase`), `:2531` (`formatFixed(..., 4)`); i18n `runs.json:721-724`, `es/runs.json:721-724`; `i18n/format.ts:147-149` (locale-aware). | Quote "Trails best base by 0.0120" (ES "0,0120"), and name the metric: "...on Accuracy". Fix the app (bug 1) or the answer is unsafe for regression runs. |
| train-11 | FIX | ES only: uses decimal points (`0.842`, `0.840`, `0.02`) while the ES UI and the older ES questions use commas (`0,78`, `0,2`, `0,27`). EN and logic fine. | `i18n/format.ts:147-149` (locale numbers); questions.yaml nav-06/mon-02/mon-06 es vs train-11 es. | Use `0,842`, `0,840`, `0,02` in ES. |
| nav-09 | FIX | Test-wise tell: the correct option is by far the longest (about 3x the others), and the distractors are straw men. Content and ES are fine. | questions.yaml:915-924. | Shorten the right option ("Classify each customer as will cancel or will stay, learning from past outcomes, and judge success by cancellations caught") and make the distractors comparable in length and plausibility. |
| mon-08 | FIX | Unlearnable fact. The 0.8 hysteresis ratio is not visible in the UI (it says "well below") and not in the lesson ("2 clean checks"); there is no field for it (the panel shows only "Clean checks to resolve"). A candidate who studied the course would pick "resolves after the second check" (0.18 < 0.2). Code answer is correct. ES also uses `0.2/0.18` dots and "drift" (see mon-09). | `services/api/pycaret_server/drift_monitor.py:107` (`DEFAULT_RESOLVE_RATIO = 0.8`), `:507` (`clean = all(psi < ratio*thr)`); i18n `en/monitoring.json:186` ("every feature well below its threshold"), `:204` (`resolveAfter`); lesson monitoring/alerts-and-retraining. | Either put the rule in the stem ("a check is clean only when every PSI is below 80% of the threshold") and test the arithmetic, or surface the 0.8 ratio in the UI/lesson first. ES: commas and "deriva". |
| mon-09 | FIX | ES terminology: "drift" where the ES UI and ES lessons say "deriva" (UI: "Umbrales de deriva", 37 "deriva" vs 7 "drift" in the ES course). Answer and EN are correct. | `drift_monitor.py:3-12`; i18n `es/monitoring.json:185`; es lessons. | "revisiones de deriva". |
| mon-12 | FIX | ES terminology ("drift", "concept drift", "ventana de referencia del drift"; mon-05 correctly uses "deriva de concepto"). BF2-watch: after BF2 a missing VALUE is imputed, but a missing COLUMN and a wrongly typed value still raise `predict_missing_columns` / `predict_invalid_value` (422), so the answer stays correct. Extra columns are no longer errors online, so do not add them to this option. | `git diff feat/studio-v2...feat/studio-v2-bf2` (`serving.py` `conform_input`, `classify_input_error`); lesson monitoring/monitoring-dashboard ("wrong columns"). | Use "deriva" / "deriva de concepto" in ES. Optional: "missing columns or values of the wrong type". |
| deploy-10 | FIX | ES only: "referencia de drift" should be "referencia de deriva". Answer correct (rollback repoints within the family, keeps slug/auth, resets `live_since`). | `api/deployments.py:758-818` (esp. `:809-811`). | ES terminology only. |

## BF2 dependency flags (answers that rely on predict-time behaviour)

| id | status |
|---|---|
| deploy-09 | Still true after BF2: `batch_predictions.py:168-195` (`validate_columns`) was not changed and still rejects extra columns unless "Ignore extra columns" is on. But the ONLINE endpoint will now silently drop extras (`serving.py` `conform_input`), so the stem must keep saying "Batch predict" and the lesson must say batch differs from online. Treat as watch-list, verdict OK. |
| mon-12 | See above: correct after BF2 (missing columns and wrong types still error). |
| deploy-06 | Not BF2-dependent. |
| Nothing else in the bank depends on BF2 (no question asks about missing numeric values at predict). |

## BF1 / wizard / BF4 check

- No question describes the old canvas except pipe-04 ("canvas"), pipe-10 ("above the canvas") and pipe-01 ("editor header": still correct, Validate/Execute/Save live in the PageHeader, `PipelineStudio.tsx:459-477`).
- BF1 (engine auto-handles string/null columns) leaves pipe-06 and pipe-07 correct as concept questions; pipe-06's distractor "every algorithm reads strings" is still false. No question claims "strings error out".
- BF4 (clustering inductive predict): no question touches it.

## OK rows (verified)

| id | basis |
|---|---|
| nav-01 | `Login.tsx:74-99` handles `?demo=1`. |
| nav-02 | `config.py:437-450` (24 h, 5 MB, 5 datasets, 10 runs, 1 concurrent, churn template); `demo.py:20-30` (invites restricted). |
| nav-03 | `FlowStepper.tsx`, `ProjectDetail.tsx:316`, i18n `workspaces.json` `flow.state` (done / next step / not started). |
| nav-04 | `nav/go.ts` (datasets at `/workspaces/:id/datasets`, pipelines/runs under the project). |
| nav-05, nav-06 | Concept, correct. |
| nav-07 | `CommandPalette.tsx:66` (Ctrl/Cmd + K). |
| nav-08 | `demo.py:208-220,246-247`; `config.py:447`. |
| data-01 | `AddDataDialog` i18n `data.json:38-42,98`. |
| data-02 | `data_sources.py:271,630` ("already exists"): same name is rejected, so a new name is the way. |
| data-03 | `DataProfile.tsx:131,171` and `QualityTab:972-`; leakage and class balance cards are only on Quality. Note: Overview also shows a compact warnings list (max 5 per severity), but Overview is not offered as an option. |
| data-05, data-06, data-07 (options 2 and 4), data-10, data-11 | Concept, correct. |
| data-08 | `api/recommendations.py:55-83` (target only from agreeing `Experiment.target`); `data_sources.py:755-762`; i18n `data.json:212`. Weak distractor 3 ("last column ... holds a single value") is odd wording, not wrong. |
| data-09 | `data_sources.py:962` (`unique == n_rows`), pill at `DataProfile.tsx:573`; see app bug 4. |
| pipe-01 | `PipelineStudio.tsx:459-477`, i18n `studio.json:182-184`, `PipelineStudio.tsx:9-14` (Validate trains nothing). |
| pipe-02 | i18n `experiments.json:132-133,141-145`. |
| pipe-03 | i18n `experiments.json:54-55,60`; `AlgorithmCard`: Automatic = defaults, tuning is a separate control. |
| pipe-05, pipe-06, pipe-07, pipe-11 | Concept, correct. |
| train-01 | i18n `runs.json:125` ("the run continues server-side if you close this tab"). |
| train-04 | i18n `runs.json:509,657-658` (View details, Tune); ES `Ver detalles`, `Ajustar`. |
| train-05, train-06, train-07 | Concept, correct. |
| train-09 | i18n `runs.json:320-321` ("lands as a new row in this run's trials table"); `api/trials.py` parent_trial_ids. |
| deploy-01 | `api/runs.py:1126-1196` (same name adds a version, `status="staging"`); ES `pruebas`. |
| deploy-02 | `api/registry.py:123-131,279-301` (direct to production is admin-only), `:325-395` (request-promotion); i18n `models.json:29,51`. |
| deploy-03 | `api/deployments.py:119,479-493` (regex, global uniqueness); no rename route (`@router` list); i18n `deploy.json:81`. |
| deploy-04 | `DeploymentDetail.tsx:41-52,200-211` (tabs Overview/Test/Monitor/Versions, PredictTester); i18n `deploy.json:124`. |
| deploy-05, deploy-06 | Concept, correct. |
| deploy-07 | Slug regex `api/deployments.py:119`. |
| deploy-08 | `auth/scopes.py:30-61,67` (predict scope; `write` also predicts but the stem says nothing else); `api/deployments.py:727-731` (X-API-Key, required scope predict). |
| deploy-09 | `batch_predictions.py:168-195`; i18n `deploy.json:173,190`; ES `Ignorar columnas adicionales`. Longest-option cue is mild. BF2 watch above. |
| mon-01 | `DeploymentDetail.tsx:212-217` (Monitor tab holds the panels), i18n `monitoring.json:185` Drift thresholds. |
| mon-02 | `drift_monitor.py:106` (`DEFAULT_PSI_THRESHOLD = 0.2`). |
| mon-03 | `drift_monitor.py:521-531` (`occurrences += 1`); i18n `monitoring.json` ("Seen once"). |
| mon-04 | `retraining.py:1-12,357,617-640` (needs a Pipeline Studio recipe; promote only if improvement >0 and >= margin; previous model untouched). Distractor "outside mlflow" false (recipe required). |
| mon-05, mon-06, mon-07, mon-11 | Concept, correct. PSI 0.27: UI report severity medium (>0.25), alert threshold 0.2, consistent with "significant". |
| mon-10 | `drift_monitor.py:33-38,105` and i18n `monitoring.json:186` ("Below about 500 values per side, random noise ... false alerts"). Option 1 ("cannot be calculated") is false. |

## App bugs and content debts noticed

1. **Blend/Stack contribution assumes higher-is-better** (`apps/web/src/pages/TrialDetail.tsx:2443-2466`): uses the first numeric metric of the ensemble, `bestBase` = max, `winning = ownScore >= bestBase`. For error metrics (MAE, RMSE, MSE, MASE, Log Loss) the "Beat / Trails best base" pill is inverted, and the bar chart legend is not direction-aware. Fix: use `isLowerBetter(metric)` as `runResults.helpers` already does.
2. **Excel/Parquet/JSON are csv_upload** and are listed in New pipeline. Lessons and learn content say the opposite (`data/add-a-dataset` note and cert question data-04). Content bug, not app bug.
3. **Leaderboard caption never names the metric in the standard flow** (`runResults.helpers.ts:135-157`, `RunResults.tsx:339-344`): shows "ranked by engine". The engine default (Accuracy/R2/MASE) is known client-side; resolve it for the caption so the lesson ("ranked by Accuracy") and train-02/train-08 become true. There is also no primary-metric control in the Pipeline wizard, so users cannot influence it.
4. **ID-like false positive on continuous floats** (`api/data_sources.py:962`): `is_id_like = unique == n_rows` for any dtype; a price/temperature column with all-distinct values gets the "looks like an ID" warning (confirmed, as the author noted). Restrict to integer-like/string columns.
5. **Online vs batch predict now disagree** (after BF2): online drops extra columns (and reports them), batch fails by default with "unexpected columns". Not a bug, but confusing and needs one sentence in the Batch UI/lesson.
6. **Monitoring list vs alert thresholds**: Drift reports list uses 0.1 / 0.25 (drifted / medium) while alerts use 0.2 (`i18n/en/monitoring.json:99`). Documented in the UI; the lesson only mentions 0.2. A mild trap for mon-02/mon-06 style questions; the stems are specific enough today.
7. **Hysteresis ratio 0.8 is a hidden constant** (`drift_monitor.py:107`): no UI field and no lesson text. See mon-08.
8. **Course lessons are stale for the new wizard**: create-a-pipeline, preprocessing-steps (canvas, "step catalog on the left", "configuration panel", "Recommendations above the canvas"), why-preprocessing ("configuration panel"), choose-algorithms ("Return to the canvas ... Save"), split-and-validate, open-the-demo (checkpoint "Pipeline Studio canvas"), start-a-run (appears fine: Validate, Model selection block, Train button; "Model selection block" is now the rail's model card, `RecipeRail.tsx modelHint`). Questions can only be as fair as these modules; update them before the exam goes live (pipe-04, pipe-10, pipe-08 depend on them).
9. **Systemic answer-length cue** in the new batch (correct option is the longest in nav-09, data-08, mon-08, mon-09, deploy-09, mon-11, train-09/10): rebalance when fixing.
10. **ES vs UI numeric formatting**: the ES UI prints comma decimals (`i18n/format.ts` is locale-aware); the new ES questions mix dots (mon-08, train-10, train-11, train-09 none). Normalise to commas.
