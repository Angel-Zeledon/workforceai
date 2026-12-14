# Task report: w2 ops-fleet (2026-12-14)

Branch `feat/w2-ops-fleet`, worktree `.worktrees/w2-ops-fleet`, base `96f7ee8fe` (feat/studio-v2-int22). Alembic `033c7586aaf7` (down `e56a92c1cb12`, the single head on the base).

## What was built (spec: waves.md section 15)

| Scope line | Result |
|---|---|
| Fleet table with SLO, drift, errors, cost, owner, sortable and filterable, bulk actions with confirmation | `GET /workspaces/{ws}/fleet` + Deployments, Fleet tab. One row per endpoint: health, p95 vs target, 30-day error budget and 1 h / 6 h burn (one grouped SQL for the fleet), drift cell (newest closed monitor window), open alerts, cost 30 d (`cost_usage`), owner, runtime and replicas. Server sort / filter / page. |
| Batch rollback / scale / pause with approvals | `POST /workspaces/{ws}/fleet/actions` (`dry_run` plan, then request), approve / reject / cancel routes, `fleet_action` kind in the unified approvals inbox. Rollback calls the deployment rollback function itself (validation gate, decision-rule recalibration); scale edits the runtime and re-applies it on its pool; pause / resume flip the status. Rollback, pause and any batch over one target need another approver; per-target isolation; audit rows; caps. |
| Autoscaling policies, scale to zero for pool-hosted runtimes (KEDA-compatible, operator opt-in) | `ops_fleet/autoscale.py`: pure `decide()` plus a controller step in the serving tick. Operator opt-in `PYCARET_FLEET_AUTOSCALER_ENABLED`, per-runtime switch, idle sleep, wake on request (gateway hook), request-rate and latency targets, cooldowns, step limit. Controller-managed runtimes are deployed without HPA / ScaledObject (and the HPA is deleted), the generated KEDA manifests remain for operators who run KEDA. CPU targets stay with the cluster HPA (the platform does not read pod metrics). |
| K8s pod logs REST route + UI | `GET /workspaces/{ws}/fleet/pods` and `.../pods/{pod}/logs` (scopes runtime, node, notebook), admin only, only pods carrying the workspace label, tail cap, previous container, secrets masked. UI: Settings, Serving runtimes, "Scaling and logs". |
| Cost per endpoint | Column in the fleet table from the existing `cost_usage` serving rows (no new accounting). |
| On-call runbooks linked to alerts | `fleet_runbooks` + CRUD; match `slo_breach`, `monitor:<metric>`, `monitor:*`, `*`; links ride in the `deployment.slo_breached` and `monitor.alert` webhook payloads; shown in the fleet row. |
| "On breach run workflow X" | New pipedag trigger kinds `monitor_alert` and `slo_breach` through the existing `fire()` (debounce, run quota, outcome on the trigger); card in the fleet row; the pipelines Triggers panel offers them. No second link table. |
| Embedding and text drift dashboard | `GET /deployments/{id}/embedding-drift` (series from monitor windows, watch / alarm guides) in the fleet row and on the Health tab. |
| deployment-runtime standalone packaging | Not in section 15 of waves.md; not done. |

Reuse, not duplication: no new measurement of traffic (PredictionLog / monitor windows / cost_usage), no new alert or trigger engine, rollback / registry / k8s client / pool manifests / approvals inbox all extended in place.

## Matrix rows

| Row | Before | After | Note |
|---|---|---|---|
| MLE-11 Autoscaling controlled by the platform | PARTIAL | REAL | Controller and scale to zero tested against the in-memory cluster only; never on a live cluster. |
| MLE-17 Embedding, text and LLM-output drift | PARTIAL | REAL for text and embeddings (dashboard); LLM-output drift stays with the online-judge rules | Image-embedding columns work when the model sends vectors. |
| MLE-18 Closed loop on alert breach | PARTIAL | REAL as a first-class link (UI + API + trigger); end to end covered with the inline pipeline engine | A real retrain pipeline on a live install is unverified. |
| MLE-31 Fleet ops view | PARTIAL | REAL | |
| MLE-30 On-call notifications | PARTIAL | still PARTIAL | Runbooks added; no PagerDuty / Opsgenie / Teams channel (not in scope). |

## Evaluation caps (PlanLimits, PlanLimitsRead, Usage rows)
`max_fleet_actions_per_day` 20, `max_fleet_action_targets` 10, `max_runbooks` 25, `max_breach_workflows` 5, `max_autoscale_policies` 3. Absent = unlimited on licensed installs. Settings: `PYCARET_FLEET_AUTOSCALER_ENABLED`, `PYCARET_FLEET_POD_LOG_MAX_LINES`, `PYCARET_FLEET_POD_LOG_MAX_BYTES`.

## Rules checklist
- No new dependency. No `mlflow` import. en + es for UI, errors (`errors.json` block, 24 codes, 7 result codes in `_error_codes.EXTRA`), docs (guides/deployments/fleet-operations, stamped), 21 + 4 help tips (at most 320 characters).
- New tables in their own `ops_fleet/models.py`; one migration. OpenAPI tag `fleet-ops` registered; routes classified in `authz.py` (tag `fleet-ops` -> deployment.manage; autoscale routes carry the `serving` tag); admin-only reads (pods, logs) enforced in handlers.
- LLM advisory only: nothing here lets an alert or an LLM act; an alert can start a pipeline, which can contain an approval step.
- Heavy work: fleet table is grouped SQL (no row loads); the controller runs in the serving tick, bounded (20 p95 probes per runtime); no unbounded work in the API.

## Tests and runs
- New: `services/api/tests/test_ops_fleet.py` (25 tests: budget, autoscaler decisions, redaction, fleet rows / sort / filter, actions with approval, rollback, quotas, controller on a pool incl. HPA hand-over and wake, pod logs, runbooks, SLO and monitor-alert workflows, embedding drift), `apps/web/src/components/fleet/fleet.test.tsx`, extra cases in `TriggersPanel.test.tsx`.
- Edited tests: `test_serving_api.py::test_serving_tick_runs_every_part` (the tick has an `autoscale` step now).

### Docker runs (rig lottery, owner policy: run once, rest stays for prod)
- `w2-ops-fleet-1`: first 9 tests of test_ops_fleet passed, stopped at a test bug (fixed).
- `w2-ops-fleet-2` (344 passed, 26 failed, 27 min): test_ops_fleet (2 tests I had written wrong, fixed), billing / inbox caps (new Usage keys missing in the `UsageItem` literal, fixed), `test_serving_api` x3 (tick set, autoscale routes tag, both fixed). Unrelated failures seen: `test_error_codes` (`agent_runtime/executor.py` non-literal codes, already in c1-api-failures.txt) and 9 in `test_managed_compute` (`training_no_matching_agent`, kubeconfig kind echo, `trial_slot_wait_seconds=0`), none touch ops-fleet code; not re-run on the base. I checked the error-code scan by hand: no missing, no orphan, no placeholder mismatch in en/es.
- `w2-ops-fleet-3` (merged HEAD `0989c2504`: test_ops_fleet 28 tests incl. cross-workspace 404s, fake-clock autoscaler cooldowns, pod-log tail / limits / RBAC; plus serving_api, billing, inbox_activity): **121 passed, 0 failed**, EXIT 0.
- `w2-ops-base-mc2`: `test_managed_compute.py` on the int22 base worktree (`sv2-int22` e96d35a25): **9 failed, 9 passed**, the same 9 as on my branch. They pre-exist and are not caused by ops-fleet.
- Web (tsc, eslint, vitest, build): pending: integrated web build (owner cancelled node runs). Written and desk-checked only. Highest risk: typed i18n keys in dynamic `t()` calls, lucide icon names, existing Deployments / ServingRuntimes tests that count tabs or buttons.

## Merge
`feat/studio-v2-int22` merged (conflicts: errors.json, help/deploy.json, settings.json en+es, UsagePlan.tsx, types.ts, _error_codes.py, release notes; all additive, resolved keeping both). The int22 head moved to `18ee2bef8677`: my migration now has `down_revision = ("e56a92c1cb12", "18ee2bef8677")` so the chain keeps one head.

## Not done / follow-ups
- Standalone deployment-runtime packaging (not in section 15).
- PagerDuty / Opsgenie / Teams channels (MLE-30).
- Autoscaler, pod logs and manifests never run on a live cluster.
- SDK / MCP wrappers for the fleet routes.
