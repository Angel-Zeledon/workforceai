# Task ACADCONTENT report

Branch feat/studio-v2-acadcontent (worktree sv2-acadcontent). Not pushed. Content, manifests and one test assertion only.

## What changed
- All 24 Foundations lessons (en + es) rewritten with: opening (what you will do and why it matters), "The idea" / "La idea", "Step by step" / "Paso a paso", "Common mistakes" / "Errores comunes" (with how the app tells you), "As a data scientist" / "Como cientifico de datos". The `checkpoint` frontmatter stays as the "what you should see" box. Labels verified against apps/web/src/i18n/locales. All lessons under 900 words (en).
- Stale UI fixed on the way: ensemble bar is Combine... / Ensamblar... (Blend models / Stack models; Soft voting, Hard voting, Averaging, Meta-learner), Tune/Ensemble under the Improve menu, Compare for two ticked models, es metric names (Sensibilidad, Linea base), registry promotion flow (Request promote, admin approves, Execute promotion, Archive, Roll back to this), es "Volver a la v", demo banner text.
- 3 new lessons (en + es, same module structure): training/ensembles-and-explanations (ensembles, trial detail, Feature importance and Permutation importance; no SHAP in the app so none mentioned), deploying/batch-predictions, deploying/api-keys-and-sdk (demo cannot create keys; noted in a Warning).
- Manifests: course.json and academy course.yaml list the new steps (training 5, deploying 6); course hours 3 -> 4. test_academy_catalog.py: "all modules have 4 steps" relaxed to ">= 4".
- es sourceHash restamped for every es file (sha1 of en, 12 chars; verified by script, 0 mismatches).
- questions.yaml untouched; forks checked every question of their module: none becomes false. Notes: train-05 es says "exhaustividad" vs leaderboard column "Sensibilidad" (wording only); train-04 / train-08 wording is looser than the page but true.

## Checks
- test_academy_catalog.py: 24 passed (PYTHONPATH must be set via PowerShell; with Git Bash the sv2-bf2 editable install won and gave false failures).
- test_academy_exams.py: 40 passed. i18n status: es 66 up to date. Learn build skipped (free RAM about 0.5 GB).
- i18n status script covers content/lessons only (courses are not covered); learn build not run (see final message).

## Open items for the owner
- "blocked in the demo" claims, the Request snapshot location on the Log tab and Lineage were carried over from old lessons without code verification (monitoring fork).
- split-and-validate keeps the 30 percent hold-out default from the old lesson, not re-verified.
- close-the-loop step 6 (manual retrain) is worded loosely.

## Verification follow-up (after merging feat/studio-v2)
- Demo blocks: confirmed in demo.py RESTRICTED_ROUTES (retrain-settings, drift-settings, alert-rules, schedules, api-keys, connections). close-the-loop and monitoring lessons now say exactly that.
- Request snapshot: confirmed, a section of the run's Log tab (RunLogPanel). Lineage: confirmed, "View lineage" on the model page opens models?tab=lineage.
- 30% hold-out: confirmed, engine default train_size=0.7.
- close-the-loop step 6: now names Run now > Retrain now > Start retrain in the Scheduled retraining card, admin-only (retrain.adminOnly), enabled only after saving an enabled schedule; plus the manual pipeline route (en+es).
- questions.yaml train-05 es option now "La sensibilidad (recall) de la clase enferma" (id/answer unchanged).
