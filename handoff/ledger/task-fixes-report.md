# Task FIXES report (docs-writer bugs)

Branch feat/studio-v2-fixes (worktree .worktrees/sv2-fixes). One commit per item; nothing pushed or merged.

| # | Item | Result |
|---|------|--------|
| 1 | Retrain schedule iris spec | Fixed. New `pages/scheduleSpec.ts` builds `{plan:'compare', data_source_id}` from the selected experiment; `scheduler.run_retrain` also falls back to the experiment's data source. Test: scheduleSpec.test.ts. |
| 2 | Drift reports copy | Fixed en/es `monitoring.json` (reference = first live predictions, training data only as fallback; alerts use a separate configurable PSI threshold, default 0.2; 0.1/0.25 are display bands, which they are). Test: i18n/driftCopy.test.ts. Threshold is not read from the API. |
| 3 | Ordinal/Label "first seen" | Fixed engine step description (`steps/encoding.py`) + en/es hyperparams.json (sorted order, unseen = -1). Test in test_steps_encoding.py. Did not touch get_feature_names_out. |
| 4 | Members roles | API `Role` literal now covers all 8 `VALID_ROLES`; unknown role = 422. UI already offered all 8. Test in test_session20.py. |
| 5 | Model library toggles | Wired: `runs.dispatch.disabled_models` filters compare and search candidates (and quota demand); a run with every model disabled gets 400. `plan="create"` by name unaffected. Notice text updated en/es. Tests: test_model_library_enforcement.py. |
| 6 | Time-series plots | Confirmed 501. Wired forecast, decomposition, acf, pacf, residual_diagnostics in `api/plots.py::_compute_time_series_plot` (series rebuilt via `prepare_time_series_frame`, holdout = last `fh` points, 400 on too-short series). Tests: test_time_series_plots.py (sktime NaiveForecaster, importorskip). Not verified against a real trained run end to end; assumes the trial pickle is a forecaster fit on the training part. |
| 7 | Webhooks | `deployment.created/rollback/deleted` emitted from api/deployments.py (not external deployments); `schedule.failed` emitted by a decorator on all scheduler handlers when a tick ends in error; delivery retries 3 attempts (backoff 1s, 3s; only transport errors, 429, 5xx); `X-Mlflow-Event/Delivery/Signature` added next to `X-PyCaret-*`; header and body delivery id are now the same uuid. Test button sends one attempt. Tests: test_webhooks_events.py. Docs page api/webhooks should be updated (event list, retries, headers). |

Notes: web checks were vitest on touched files only (no full typecheck/lint/build run). API tests run per file (session20, webhooks_events, time_series_plots, model_library_enforcement, billing -k subset).
