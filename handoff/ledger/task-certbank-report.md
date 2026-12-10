# Task CERTBANK report: certification bank for "Mlflow Foundations"

Worktree `.worktrees/sv2-certbank`, branch `feat/studio-v2-certbank` (base feat/studio-v2-academy2). Not pushed or merged.

## Overlap with practice material
The 40 existing questions were already the separate, server-only certification bank
(`academy/courses/foundations/questions.yaml`); the lesson/module quizzes live in the site content
(`apps/learn/content/lessons/*.mdx` front matter) and `test_exam_questions_are_not_copied_from_public_lesson_quizzes`
already enforces no copied prompt. So no split was needed: the bank was extended in place with 24 new questions.
No loader change.

## Result
- Bank: 64 questions (40 app = 62.5 %, 24 concept). Draw set to `{app: 18, concept: 12}` = 30 questions, `time_limit_minutes: 60`.
- Per module (app/concept): navigation 6/3, data 6/5, pipelines 7/4, training 7/4, deploying 8/2, monitoring 6/6.
- Correct-answer slots (single): 14/14/14/15 for positions 1-4. 7 multi-answer questions in total.
- New ids: nav-07..09, data-08..11, pipe-08..11, train-08..11, deploy-07..10, mon-08..12. Each has en + es.
- Every new question has a `# verified:` YAML comment with the file/line that proves the answer (concept questions say so).
- Tests: catalog and exams tests updated to the 30-question exam; new test `test_foundations_bank_is_well_formed`
  (unique prompts, no "all of the above", no PyCaret, answer slots 18-32 %).

## Verification table (app questions, against feat/studio-v2 f442aa04)
| Q | Proof |
|---|---|
| nav-07 Ctrl+K | apps/web/src/components/CommandPalette.tsx:66 |
| nav-08 demo 5 MB refusal | pycaret_server/demo.py:213-252, config.py:447; full account 64 MB data_sources.py:90 |
| data-08 no-target cards | api/recommendations.py:55-81, en/data.json:206 |
| data-09 ID-like | api/data_sources.py:958, :1060 |
| pipe-08 Save = next version | api/pipeline_specs.py:589-632 |
| pipe-09 regression strategies | api/cv_settings.py:28, web ValidationSettings.helpers.ts:10 |
| pipe-10 recommendations rule-based | api/recommendations.py (recommend_steps) |
| train-08 default metric R2 | engine core/supervised.py:268; web runResults.helpers.ts:150 |
| train-09 tune adds a trial | api/trials.py:69,90 |
| train-10 blend contribution | web en/runs.json:711-713 |
| deploy-07 slug | api/deployments.py:119,480 |
| deploy-08 predict scope | auth/scopes.py:42-61, deployments.py:732 |
| deploy-09 extra columns fail | batch_predictions.py:168-195, web deploy.json:173-191 |
| deploy-10 rollback | api/deployments.py:758-818 |
| mon-08 hysteresis 0.8x | drift_monitor.py:107,456-520 |
| mon-09 pinned reference | drift_monitor.py:3-12 |

## Surprising / possibly buggy findings
1. **ID-like false positives (data_sources.py:958):** `is_id_like = unique == n_rows` for any dtype. A continuous float column
   (price, temperature) with all-distinct values is tagged ID-like and gets the warning "almost certainly not a feature".
2. **Lesson text vs ranking caption (runResults.helpers.ts:133-157):** a server-stamped trial rank wins over the Accuracy/R2/MASE
   default, so a run with no chosen metric may show "ranked by engine" instead of "ranked by Accuracy" as the lesson says. I did not
   check in a browser. I avoided asking about the caption.
3. **Alert resolution is not "2 clean checks below the threshold":** clean means every PSI < 0.8 x threshold (0.16 by default); a
   PSI between 0.16 and 0.2 resets the streak and the alert stays open. The UI says "well below"; the lesson omits it (mon-08 tests it).
4. **Batch predict rejects extra columns by default** (including a `prediction` or target column left in the file); the lesson says
   nothing. Opt-in "Ignore extra columns". The API output also renames a clashing `prediction` column to `prediction_predicted`.
5. **Drift reference fallback:** with fewer than 2x reference logs but at least 50, the training data is used; with 50+ logs a feature is
   still scored only with `min_samples` (500) values per side. The lesson says "refuses to score"; real behaviour has the fallback.
6. **Profile target:** taken from `Experiment.target` only when all experiments on the data source agree; two pipelines with different
   targets on one data source silently give no target cards (recommendations.py:55-81).
7. **Alert "strictly above":** a PSI exactly equal to the threshold is not a breach (drift_monitor.py `psi > thr`).

## Fix round 1

Branch `feat/studio-v2-certbank` (worktree `sv2-certbank`): merged `feat/studio-v2` first, then edited
`services/api/pycaret_server/academy/courses/foundations/questions.yaml`. Bank stays at 64 (40 app, 24 concept); every changed app
question carries a fresh `# verified:` citation checked against the merged code. Correct-answer slots were not moved (slot-balance test).

### Rewritten
- **data-04**: old premise was false (Excel/Parquet/JSON become `csv_upload`). Now asks which sheet of a multi-sheet workbook becomes the
  data source (the one chosen in the Sheet field). Cites AddDataDialog.tsx:161-185, data_sources.py:476-486.
- **train-02**: leaderboard caption question dropped (app fix pending). Now: order the All models table by Training time via the column
  header, again to reverse. Cites RunResults.tsx:185-193, 363-366.
- **train-08**: primary-metric question dropped (not reproducible in the wizard, caption pending). Now: Compare in the candidate page header
  (CompareDialog). Cites TrialDetail.tsx:405-411, 1642-1684.
- **mon-08**: hidden 0.8 resolve ratio replaced by a visible feature: per-feature override in Drift thresholds. Cites DriftAlertsPanel.tsx,
  drift_monitor.py:117,125.

### Fixed
- **pipe-04**: no "canvas"; "recipe", framed as recommended order with reasons (not an enforced rule).
- **pipe-08**: stem now says finish the step editor with "Save step" then header Save (ES "Guardar paso" / "Guardar en la cabecera").
- **pipe-09**: EN labels now "Group k-fold" / "Stratified group k-fold" (ES already matched the UI).
- **pipe-10**: asks about the Recommendations card, explicitly not the Pipeline assistant; dropped "above the canvas".
- **train-03**: baseline answer is "dummy reference model that predicts a constant and is never ranked" (true for classification and regression).
- **train-10**: "0.0120" (ES "0,0120"), names Accuracy (UI pill assumes higher-is-better), ES uses the UI label "Aporte de la combinación".
- **train-11**: ES decimal commas (0,842 / 0,840 / 0,02).
- **nav-09**: options rebalanced (correct was 3x longer).
- **mon-09, mon-12, deploy-10**: ES "deriva" / "deriva de concepto"; mon-12 option now "missing columns or wrongly typed values" (correct before and after BF2).

### Length cue (all questions, EN and ES)
Distractors lengthened / correct options trimmed in: nav-07, data-01, data-02, data-08, data-10, pipe-03, pipe-07, pipe-11, train-01,
train-04, train-07, train-09, deploy-01, deploy-02, deploy-06, deploy-08, deploy-09, mon-01, mon-05, mon-09, mon-10, mon-11 (plus the ids
above). Result: single-answer questions where the correct option is strictly the longest fell from a clear majority of the new batch to
14/57 EN and 13/57 ES (about chance, 25%); mean correct/distractor length ratio 1.00 EN, 1.01 ES. Also train-09 ES "Ranking" instead of
"tabla de clasificación".

### Not done (out of scope, flagged)
- Lessons in `apps/learn/content/courses/foundations` still carry the stale claims (data/add-a-dataset "Excel is not listed in New pipeline",
  leaderboard caption "ranked by Accuracy", canvas wording). Update before the exam goes live.
- The app bugs listed above (blend contribution direction, caption never names the metric, ID-like on floats) remain open.
