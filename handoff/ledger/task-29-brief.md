## Task 29: Time series and anomaly detection in the Studio

**Do:** Lift the Studio's time-series rejection: compile steps for
time-series (only transforms valid for the target series / exogenous columns)
and anomaly tasks, with the Algorithms step and results working for both
(forecast horizon + fold settings for time series; anomaly score
distribution for anomaly). Tests.
**Depends on:** Tasks 2, 5, 7.

**Controller notes:** Worktree `.worktrees/sv2-t29`, branch `feat/studio-v2-t29`, base 3da21ae8 (T14 recommendations, T17 per-algorithm tuning, T20 baseline, T31 ensembles, T34 pipeline assistant all merged). Find where the Studio / pipeline-spec compiler rejects time_series today (grep services/api and apps/web for "time_series" rejections) and lift it. Baseline (T20) and ensembles (T31) are supervised-only: make sure they stay off for time series and anomaly (no crash, hidden or disabled with a short reason). Time series: forecast horizon (fh) + fold / fold_strategy settings, each with a "?" tooltip (what / range / effect). Anomaly: results show an anomaly-score distribution chart from real data (no fabricated numbers). Keep existing classification/regression/clustering behaviour unchanged. Tests: API compile/dispatch tests for both tasks + vitest for the new step UI. Machine is low on memory: run single test files, never the full server suite.
