# Task F3 report: a Run's terminal transition fires its side effects once

**Status:** DONE_WITH_CONCERNS (see Concerns: memory-pressure kills during test runs, drift-alert open not guarded)
**Branch / worktree:** `feat/studio-v2-f3` in `.worktrees/sv2-f3`, base `5ca28928`, merged with `feat/studio-v2` @ `9530a970`

## Commits

| SHA | Summary |
|---|---|
| `27606d21` | fix(api): a Run's terminal transition fires its side effects once |
| `35628ab2` | Merge feat/studio-v2 into feat/studio-v2-f3 (release-notes conflict, kept both; orchestrator auto-merged) |

## The bug

`reconcile_run_status` read `run.status`, checked it was not terminal, then assigned the new status on the ORM object and committed. Two finalisers could both read `running` before either one committed, for example:

- two trial workers that both see the last trial finish;
- a retried delivery;
- a stale reconcile.

Both then flipped the Run terminal and both ran the terminal side effects:

- `run.*` webhooks;
- the T25 run-finished email (`notify_run_finished`, called from `_fire_run_event`);
- rank / `is_best` stamping;
- `retraining.finalize_for_run`;
- git auto-publish.

A related bug: the in-flight branch always wrote `run.status = "running"`. A worker with a stale view could pull a Run that another worker had just finalised back to `running`, and it then stayed there for good.

## Fix (`services/api/pycaret_server/runs/orchestrator.py`)

- **New `_claim_run_status(session, run_id, status, **values) -> bool`.** It runs `update(Run).where(Run.id == run_id, Run.status.notin_(TERMINAL_RUN_STATUSES)).values(...)` and returns `rowcount == 1`. The caller owns the commit.
  - Postgres re-checks the WHERE clause after waiting on the row lock.
  - SQLite serialises writers.
  - Either way, exactly one caller wins.
- **`reconcile_run_status`:**
  - It now works out `new_status`, `error`, `finished_at`, `duration_ms` and `leaderboard` without changing the ORM row.
  - It then claims the transition. A loser rolls back and returns.
  - Only the winner stamps ranks, commits, and fires the webhook, email, retrain decision, auto-publish and broker close.
  - The in-flight branch claims `running` only when the Run is not already `running`, and the claim never moves a terminal Run.
- **`RunOrchestrator._transition`** (the legacy single-call `_execute` path) now claims its status the same way and returns `bool`. `_execute` fires `run.succeeded/cancelled/failed` only when `_transition` returns True.
- **Left alone, as the coordinator asked:**
  - Trial terminal writes are unchanged; T28's `_finish_trial_if_active` covers them, and it merged cleanly next to this change.
  - The `queued -> running` bump in `execute_trial_job` only fires `trial.running` and is also unchanged.

## Tests

New file `services/api/tests/test_run_finalise_once.py`:

- **Race test.** Two threads on separate sessions run `reconcile_run_status`. A `threading.Barrier` holds both right after they read the Run as `running`. The test asserts one `run.succeeded` webhook, one email, the correct leaderboard order and the correct ranks.
  - Before the fix it failed: `['run.succeeded', 'run.succeeded']`.
- Finalising a Run twice in sequence fires once.
- `_claim_run_status` from a stale session cannot overwrite a terminal Run or move it back to `running`.
- Legacy `_transition` returns False for the loser and leaves the row unchanged.

Results:

- **Before the merge:**
  - `test_run_finalise_once.py`: 4 passed.
  - `test_drift_alerts_retraining.py`: 33 passed. It drives the real reconciler, including the retrain decision.
  - One more regression process passed (10 passed, 1 skipped). That count fits `test_task30_optuna_tuning.py`, but the log does not name the file.
- **After the merge:**
  - `test_run_finalise_once.py`: 4 passed.
  - `test_baseline_trial.py`: 15/15 passed. In the concurrent run, 14 passed before the process was killed for low memory; the 15th (`test_baseline_only_for_supervised_tasks`) then passed when run alone.
- **Ruff** check and format are clean on both changed Python files.

## Release notes

One `FIXED` line was appended under "Session 2026-11-11 — Studio v2", Fixed section. In the merge it sits after the entries from `feat/studio-v2`.

## Concerns

1. **Test runs were killed for low memory.** The harness killed background test processes twice. Because of that, `test_trial_metrics_cv_mean.py` (F1) was never confirmed on this branch. The diff does not touch `_fit_experiment_from_payload` or `_cv_mean_metrics`.
2. **Drift-alert open is not guarded (out of scope).** `drift_monitor` opens a `DriftAlert` and emails with an INSERT after checking for an open alert. Two concurrent evaluations of the same deployment could open two alerts and send two emails. The real fix is a partial unique index (one open alert per deployment) plus a migration, so it is left as a follow-up.
3. **Trial webhooks were not changed.** A redelivered trial job is handled by T28's `_finish_trial_if_active`, not by this task.
