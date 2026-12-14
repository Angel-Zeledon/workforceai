## Follow-up F1: leaderboard metrics are the CV mean, plus T31 cleanup

**Do:**
1. Bug (found by T31): trial/leaderboard metrics are taken from the FIRST CV fold row instead of the CV "Mean" row in `orchestrator.execute_trial_job`; ensembles mirror it in `runs/ensembles.py` `_comparable_metrics`. Use the mean (and keep the std where the schema allows, e.g. a separate `metrics_std` or `cv` block — only if it doesn't break consumers). Check every reader of the per-fold table (engine `pull()` output shape: fold rows 0..k-1 plus "Mean"/"Std" rows; tuned models; time series; anomaly/clustering which have no folds). Regression test that fails on the old behaviour (a fake/pinned pull table where fold 0 != mean).
2. T31 M5: extract the duplicated fit setup (RunSpec build, data load, pipeline-spec injection, `_build_experiment`, fit) from `runs/ensembles.py` and `orchestrator.execute_trial_job` into one helper, e.g. `_fit_experiment_from_payload(payload, setup_override) -> (exp, df)` in orchestrator.py, used by both. Keep T20 baseline, T17/T30 tuning (incl. optuna run-time check) and T29-adjacent behaviour intact.
3. T31 N3: delete the dead `blend`/`stack` branches in `orchestrator.execute_trial_action` (only tune and ensemble callers remain — verify by grep).
4. Release notes (append under the "Session 2026-11-11 — Studio v2" block): `FIXED` leaderboard/trial metrics now the cross-validation mean (were fold 1); `REMOVED` legacy `POST /api/v1/runs/{id}/blend` and `/stack` ("they 404'd for v2 trials; use `POST /api/v1/runs/{id}/ensembles`").

**Controller notes:** Worktree `.worktrees/sv2-f1`, branch `feat/studio-v2-f1`, base d145113a. Existing stored trials keep their old metrics (no data migration) — mention in the release note. Low memory: single test files only.
