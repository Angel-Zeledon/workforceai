# F5: idempotent drift-alert open

Branch feat/studio-v2-f5, commit 05123e62 (base 9a6a9f25). Not pushed or merged.

- Key: one live (open or acknowledged) alert per deployment, since an alert aggregates all breached features. Partial unique index `uq_drift_alerts_one_live_per_deployment` (sqlite_where and postgresql_where) on drift_alerts(deployment_id).
- Migration a4c1d7e9b352 (down 492abec9d229), single head. It resolves duplicate live alerts first (newest kept), then creates the index.
- drift_monitor.evaluate_drift_report: insert in a savepoint. On IntegrityError, fold the check into the existing alert (occurrences++) and send nothing. Only the inserting caller notifies. If the winner already resolved, it returns None.
- Tests: new tests/test_drift_alert_idempotent_open.py (two racing openers give 1 row, 1 webhook, 1 email; index rejects a second live alert) plus test_drift_alerts_retraining.py: 39 passed. Postgres not run.
- Release notes line added under Session 2026-11-11, Fixed. orchestrator.py untouched.
