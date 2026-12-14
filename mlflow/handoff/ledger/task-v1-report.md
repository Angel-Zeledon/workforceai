# Task V1: API test shard 1 report

- Worktree: `.worktrees/sv2-v1`, branch `feat/studio-v2-v1`, base `38ee22fa`
- Install: `uv sync --inexact --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text`
- Command: `PYCARET_TEST_TIMEOUT_FACTOR=3 uv run --package pycaret-server pytest <file> -q -p no:cacheprovider`, at most 2 files at a time
- Commit: `6d11e6fc` test(api): deploy-kit non-member check expects 404, not 403

## Totals

First run: 221 passed, 1 failed, 2 skipped. After the fix: 222 passed, 0 failed, 2 skipped. 0 flaky.

## Per-file results

| File | Result | Time |
|---|---|---|
| test_batch_predictions.py | 16 passed | 8m16s |
| test_connections_new_kinds_api.py | 27 passed | 12m07s |
| test_datasource_driver_http.py | 33 passed | 1m39s |
| test_datasource_driver_postgres.py | 6 passed | 28s |
| test_deploy_kits.py | 11 passed, **1 failed**, 1 skipped. After the fix: failing test passes | 17m14s |
| test_ensembles_validation.py | 18 passed | 1m57s |
| test_external_deployments.py | 20 passed | 10m25s |
| test_phase9_finish.py | 10 passed | 9m42s |
| test_pipeline_specs_model.py | 2 passed | 1m03s |
| test_plots_endpoints.py | 11 passed | 5m30s |
| test_queue_redis_timeouts.py | 12 passed | 19s |
| test_recommendations_api.py | 12 passed | 7m12s |
| test_session21.py | 12 passed | 4m02s |
| test_session25.py | 13 passed | 10m34s |
| test_session33_notebooks.py | 4 passed, 1 skipped | 1m20s |
| test_storage.py | 11 passed | 5s |
| test_trial_metrics_cv_mean.py | 3 passed | 31s |

## Flaky tests

None. The single failure reproduced in isolation (5m21s run) and was deterministic.

## Fixes

### `test_deploy_kits.py::test_kit_denied_to_non_members` (stale expectation from the integration)

- **Symptom:** `assert 404 == 403`, body `{"detail":"run not found"}`.
- **Root cause:** two features merged together. The deployment-kits branch (`c2ad783a`, `2b9d891b`, 2026-11-11) wrote this test when run routes answered 403 to non-members of the workspace. The project-roles feature (`64999ff8`, 2026-11-12) was developed separately and is not an ancestor of the kits commits. It routes all run and trial access through `project_access.require_run_role`. Its documented contract (module docstring) is that a caller with no access gets the same 404 as for a missing resource, so other people's ids cannot be probed. The kit export (`runs.py`, export route, then `_trial_access`, then `_run_access`) follows that contract. The behaviour is correct and the test was stale.
- **Fix (`6d11e6fc`):** the test now asserts 404 with the exact body `{"detail": "run not found"}` and keeps the JSON content-type check. This is stricter than before, not weaker. No production code changed. No separate regression test was added, because the updated test is the regression check for this route.

## Skipped (environment, not failures)

- `test_deploy_kits.py` Docker build test: `Docker not available` (no Docker daemon on this machine).
- `test_session33_notebooks.py::test_docker_manager_inspect_smoke`: opt-in, needs `PYCARET_NB_DOCKER_SMOKE=1`.

## Unfixed / for others

- Nothing left unfixed in this shard. No failure needs a change to `runs/orchestrator.py`.
- Noise only: test_deploy_kits prints `monitor flush failed (... WinError 10061 ...); dropped 3 records`. A monitoring flush tries a local endpoint that is not running. It is harmless and does not affect results.
- Ops note: the background runner was stopped by Claude Code for low system memory, but only after every file had finished (its summary reached DONE). No results were lost.
