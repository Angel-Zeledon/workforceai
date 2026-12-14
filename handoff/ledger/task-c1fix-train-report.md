# c1 fix: area `train` (branch fix/c1-train, base 03a94e223)

## Root causes and fixes
- **dltrain (~20 tests)**: `HelloBody` in `agent_protocol.py` dropped `capabilities` and `advertise_addr`. Ported 1c18ab3cf from feat/studio-v2-dltrain (conflict with the reproducibility fields resolved: all five fields kept).
- **hpo (about 25 tests)**: HPO errors are now `ApiError` (body `{"detail": str, "code", "params"}`); tests still read `detail["code"]`/`detail["params"]`. Tests updated (`test_hpo_api/inline/agent`). Test change only: the envelope was a deliberate later change.
- **scale_core (3)**: cherry-picked 4197b8c4b from feat/studio-v2-scale (unknown pushdown column code is `scale_column_not_found`; duckdb view/table name clash in the as-of fixtures; error-code scan allowlist).
- **monitor2_engine (3)**: the `_truth` helper omitted the NOT NULL `observed_at`. Test fix.
- **drift_alerts_retraining (1)**: `retrain_config` gained `exclude_acted` (action monitor). Test expectation updated.
- **rai_api overview (1)**: product fix. `rai/interfaces.fairness_summary` returned the new stable fairness summary, which nests rows under `assessments.group_parity`; the overview and scorecard read a flat `attributes`. Added the flat list.
- **xai_shapley (1)**: test budget (1500 evals for 12 background rows x 1 row) never forced a shrink; budget is now 100.
- **finetune (1)**: `test_job_validation` posts 11 jobs against `finetune_create_per_hour=10`; test raises the cap via env.
- **explain_api, autofe_api, rai (setup errors, "queued" / "did not finish")**: load-related in the 6-way c1 campaign (55 min run); passed in the isolated run.
- **dltrain_frameworks onnx (1)**: `pytest.approx` cannot take nested lists; flattened. Test only.
- **hpo pareto (1)**: (0.9, 50) is dominated by (0.95, 40), so the front is 2, not 3. Test only.
- **hpo cancel (1)**: the cancel route sets `cancelled` at once, the worker settles the running trial moments later; the test now waits for `running == 0`.
- **dltrain_e2e (1)**: needed `JobRun` exported by `mlflow_es.tracking` (the package `tracking/` shadowed `tracking.py`). Cherry-picked 81c2eaa6a from fix/c1-clients (same change, also touches the MCP server scopes there; identical content so it merges cleanly), and the test asserts `tracking/_job.py`.
- **engine (3)**: `get_data` with `PYCARET_DATASETS_DIR` ignored `folder`, so the seasonal index returned the common index (8 cols, not 12): fixed to look in `<dir>/<folder>/`, and the test skips when a GitHub-only folder is unreachable. Clustering/anomaly equality tests hit the deliberately added `NearestTrainingRowClusterer` / `TabularDetector` wrappers: the test helper unwraps them.
- Also fixed a stray merge-marker commit I made while porting (resolved in the next commit).

## Runs
- `c1fix-train-eng`: 3 passed (test_models clustering+anomaly equality, test_datasets).
- `c1fix-train-2`: all 14 API files, 297 passed, 3 skipped, 4 failed (the four above, all fixed afterwards).
- `c1fix-train-3`: the 4 remaining tests: 7 passed, 3 skipped, 1 failed (pareto: the test also listed trial 0 as a front member; trial 3 dominates it).
- `c1fix-train-4`: all of test_hpo_api.py, 48 passed.
- Final state: every file on the list passes; the last full 14-file run was `c1fix-train-2` plus the targeted re-runs above (the 4 failures of -2 are covered by -3/-4). Not re-run as a single 14-file batch (30 min).
