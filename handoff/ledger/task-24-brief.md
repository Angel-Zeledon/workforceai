## Task 24: Drift alerts and scheduled retraining (API + web)

**Do:** Per-deployment drift thresholds (PSI per feature; default 0.2) checked
on a schedule (reuse `schedules`); breaches create an alert record and fire
the workspace's webhooks (existing) and email (Task 25, if configured).
Scheduled retraining: a schedule that re-runs a pipeline spec on the latest
dataset version and promotes the new model **only if** it beats the current
deployment's model on the primary metric by a configurable margin; every
decision logged and visible. Tests.
**Depends on:** Tasks 22, 25 (email optional at runtime).

