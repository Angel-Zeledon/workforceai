# task-ghang: API test hang at teardown/exit (Windows)

Branch feat/studio-v2-ghang, fix commit 239a04ff.

## Root cause (app bug, deadlock, not a lingering thread)
`reset_orchestrator()` held `_orchestrator_lock` while calling `orch.shutdown()`
(`ThreadPoolExecutor.shutdown(wait=True)`). An in-flight trial job worker
(`execute_trial_job`, orchestrator.py ~L1203) calls `get_orchestrator()`, which needs the
same lock. Reset waits for the worker, the worker waits for the lock: deadlock.
Triggered whenever the app lifespan / fixture teardown runs while a job is still training,
e.g. `test_clustering_compare_gets_no_baseline` (submits a run, never waits for it).
The P6 conftest watchdog never started because the hang is inside the fixture teardown,
long before `pytest_unconfigure` arms it.

Evidence: faulthandler dump at teardown: main thread in `client` fixture `TestClient.__exit__`
-> lifespan -> `reset_orchestrator` -> `orchestrator.shutdown` -> `ThreadPoolExecutor.shutdown` join;
worker thread `pyc-run` blocked in `get_orchestrator` (orchestrator.py:1703, `with _orchestrator_lock`).

## Fix
`reset_orchestrator()` detaches the singleton under the lock and joins outside it.
Regression test `test_reset_orchestrator_does_not_deadlock_with_in_flight_worker`
(hangs without fix, passes with it).

## Timings
- Before: `-k clustering_compare` hung (killed by 300s timeout; also 100s timeout in 2nd repro).
- After: 1 passed in 21s; full test_baseline_trial.py: 21 passed in 111s, process exits ~4s
  after the last test, no watchdog message.
- Regression: test_runs.py + test_run_finalise_once.py: 10 passed, 38s.
- ruff check/format clean on touched files (pre-existing F811 in test_drift_alert_idempotent_open.py, untouched).

## Notes
Stray `get_orchestrator()` calls after reset lazily create a fresh orchestrator, but
ThreadPoolExecutor spawns threads lazily so nothing lingers unless it is submitted to;
conftest `_stop_orchestrator_pool` still covers that at exit.
