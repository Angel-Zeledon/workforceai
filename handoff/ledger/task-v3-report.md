# Task V3 report: API test shard 3

Worktree `.worktrees/sv2-v3`, branch `feat/studio-v2-v3`, base `38ee22fa`.
Command: `PYCARET_TEST_TIMEOUT_FACTOR=3 uv run --package pycaret-server pytest <file> -q -p no:cacheprovider`, at most 2 files at a time.

## Per-file results (first run)

| File | Result | Time |
|---|---|---|
| test_api.py | 21 passed | 534s |
| test_comments.py | 23 passed | 627s |
| test_datasource_driver_bigquery.py | 46 passed | 138s |
| test_datasource_driver_mysql.py | 10 passed | 42s |
| test_datasource_driver_snowflake.py | 16 passed | 66s |
| test_email_reset.py | 29 passed | 488s |
| test_explain_api.py | **6 passed, 1 failed**, fixed: 7 passed | 437s |
| test_llm_advisories.py | 6 passed | 159s |
| test_pipeline_specs_api.py | 12 passed | 164s |
| test_pipeline_specs_time_series_anomaly.py | 26 passed | 251s |
| test_profile_signals_api.py | 11 passed | 127s |
| test_ratelimit.py | 15 passed | 64s |
| test_session19.py | 9 passed | 82s |
| test_session23.py | 8 passed | 79s |
| test_session32_revert_phase0.py | **2 passed, 4 failed**, fixed: 6 passed | 136s |
| test_signup.py | 16 passed | 114s |
| test_test_infra.py | 11 passed | 5s |
| test_use_case_templates.py | 10 passed | 60s |

First run: 277 passed, 5 failed (282 tests). After the fixes, all 282 pass. No optional-dependency skips or failures.

## Fixes

1. **`731a0f65` test(api): session32 compare tests account for the baseline trial.**
   - Failing tests: `test_trial_belongs_to_run_via_run_id`, `test_compare_decomposes_into_multiple_jobs`, `test_run_succeeds_when_all_trials_succeed`, `test_experiment_scoped_trials_endpoint`.
   - Cause: T20 adds a baseline (dummy) reference trial to every supervised compare run (`runs/dispatch.py`). The baseline has its own trial Job and leaderboard row and is never ranked or best. The tests still counted only the user-selected models: they expected 3 or 2 and got 4 or 3.
   - The expectation was outdated; the behaviour is intended. Earlier commits 358f36c2 and 2fccdb73 updated other tests for the same reason.
   - Change: the user-trial assertions are unchanged. The tests now also assert exactly one baseline: model `dummy`, status succeeded, rank `None`, `is_best` false, one leaderboard row flagged `Baseline`.
2. **`10eef368` test(api): trial explain non-member check expects 404, not 403.**
   - Failing test: `test_trial_explain_denied_to_other_workspace_member` (got 404, expected 403).
   - Cause: project roles (T27, `api/project_access.py`) return the same 404 as a missing resource to callers with no access, so ids cannot be probed. The explain feature came from another branch and still expected 403. Commit 6d11e6fc set the precedent with the same change to the deploy-kit test.
   - Change: the test now expects 404 and checks that the body carries no explain record.

Nothing touched `runs/orchestrator.py`, and no failure needs an orchestrator fix.

## Flakiness

- No test failed first and then passed on a plain rerun. Both failures were deterministic: the explain 403/404 failure also reproduced in sv2-v6 on the same base.
- After the explain fix, the first single-test rerun failed while another pytest file ran in parallel. Its output was truncated, so the cause is unknown. Two later runs passed: the single test, then the whole file (7/7). This is most likely load.
- The suite is slow under shared load: test_api took about 9 min and test_comments about 10 min.

## Harness incident (for the coordinator / V6)

The scratchpad directory is shared by all agents. My first runner script, `scratchpad/run1.sh`, was overwritten by V6's script with the same name. Some of my xargs workers then ran these shard-3 API files inside **`sv2-v6`** with `--no-sync`, writing to `v6logs/`:

- datasource_driver_bigquery, mysql and snowflake
- email_reset
- explain_api
- llm_advisories
- pipeline_specs_api
- pipeline_specs_time_series_anomaly
- profile_signals_api
- ratelimit
- session19
- session23

Those entries in `v6logs/summary.txt` are not V6's and should be ignored. I killed that process tree and reran everything in sv2-v3 from a private `v3logs/v3_runner.sh`.

## Left unfixed

Nothing in shard 3.
