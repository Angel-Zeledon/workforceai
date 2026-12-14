## Task 30: Bayesian / Optuna tuning

**Do:** Add `"optuna"` (TPE) to the tuning choices of Task 17 via an optional
`tuning` extra (ADR), with trial budget and timeout; persist the optimisation
history and show it as a chart on the trial page. Tests skip without optuna.
**Depends on:** Task 17.

**Controller notes:** Worktree `.worktrees/sv2-t30`, branch `feat/studio-v2-t30`, base 3da21ae8. T17 per-algorithm tuning (random/grid, limits, `tuning` on the Job payload, `model_tuning` stripped in dispatch `_COMPARE_ONLY_KEYS`, tuning result stored on the trial) is merged — extend it, don't fork it. The baseline (T20, `payload["is_baseline"]`) must never be tuned. The engine's `tune_model(search_library="optuna")` already exists — check it. Optional extra: add `tuning = ["optuna>=…"]` with markers so `uv sync --all-extras` never fails on any platform; relock with `uv lock` only touching optuna and its deps; ADR appended at top of docs/revamp/DECISIONS.md; release-notes line appended. CI: optuna is small, it may stay in --all-extras. Trial budget (n_trials) and timeout (seconds) with limits mirrored from server settings and "?" tooltips. History chart on TrialDetail (real data only; empty state when absent). Tests skip with `pytest.importorskip("optuna")`. Note: T29 runs in parallel and edits the Algorithms step for time series/anomaly — keep your Algorithms-step edits local to the tuning controls to minimise conflicts. Machine low on memory: run single test files, never the full suite.
