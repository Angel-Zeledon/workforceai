# Enterprise track report (2026-12-13)

Written by the enterprise session at the coordinator's request. No push, no merge. Base of every branch: `feat/studio-v2-int21` (03a94e223) via `feat/studio-v2-enterprise`.

## 1. Branches and HEAD

| Branch | HEAD | What it holds |
|---|---|---|
| `feat/studio-v2-enterprise` | 5cda8dc68 | HMAC-signed checksums on serialized artifacts (`artifact_integrity/`, sidecar `.sig`, verified before `cloudpickle.loads`); `trace_id` / `model_version_id` / `input_hash` on `prediction_logs` + `trace_id` in the predict response; docs pages `security/artifact-integrity` and `monitoring/prediction-tracing` (en+es) and nav entries |
| `feat/ent-errors` | 4c8cecb12 | coded 409 `artifact_integrity_failed` on predict (gateway + app handler), en+es strings |
| `feat/ent-dryrun` | c3537ebe3 | `?dry_run=true` / body `dry_run` on predict: no log row, counters, metrics, shadow, sampling |
| `feat/ent-estimate` | 959773719 | `runs/estimator.py` + `POST /api/v1/runs/estimate`, code `estimate_unknown_task` |
| `feat/ent-rundiff` | e65bcb149 | `runs/run_diff.py` + `GET /api/v1/runs/{id}/diff/{other}` |
| `feat/ent-contract` | e37fe5bda | `data_doctor/contract.py` + `POST /api/v1/data-contracts/check`, nine `contract_*` codes |

Branches opened afterwards (wave AGENTS / BI / ANALYST). The agents were stopped on the coordinator's message; all are PARTIAL and NOT RUN:

| Branch | HEAD | State |
|---|---|---|
| `feat/studio-v2-leaderlock` | 5d11f9064 | `leader.py` (Redis + DB lease), scheduler gated on the lease, migration; tests written, not run |
| `feat/studio-v2-llmbase` | b98745461 | genaiops + ragops merge into the enterprise base, 9 commits; one test run was still in the rig, outcome unknown |
| `feat/studio-v2-agentcore` | efb186663 | design note + `errors.py`, `jsonschema_lite.py` only |
| `feat/studio-v2-bi-semantic` | 24d75243a | design note, tables, migration only |
| `feat/studio-v2-bi-rls` | 4e562a838 | design note, three models, migration, plan caps; seam/executor/UI not built |
| `feat/studio-v2-analyst-dash` | f22fed704 | backend + web foundations committed; pages, routes and vitest missing; known typecheck error (`formatDateTime` extra arg in ShareDialog/VersionsDialog) |
| `feat/studio-v2-analyst-sql` | e917804b5 | backend (run, compile, schema, saved queries, caps, migration) + web parts; `pages/Queries.tsx` missing so `tsc` fails; NOT RUN |
| `feat/studio-v2-analyst-reports` | 7937769b2 | backend + Reports page; web wiring, i18n, vitest, docs missing; NOT RUN |
| `feat/studio-v2-analyst-pivot` | fd53027e1 | backend (`pivot/`, API, tests written); web missing; NOT RUN |

`feat/studio-v2-analyst-explore` (48 commits ahead) is not from this session.

## 2. Verified in Docker (log in handoff/testrig/logs)

| Label | HEAD tested | Files | Result |
|---|---|---|---|
| ent-py1 | 69d751d87 | integrity tests + error codes | collection error (package dir `artifacts/` is gitignored, never committed); fixed by renaming to `artifact_integrity/` |
| ent-py2 | d8619a35a | `test_artifact_integrity.py`, `test_error_codes.py` | 6 passed, 6 failed (the 6 are the pre-existing `test_error_codes.py` failures) |
| ent-py3 | 5cda8dc68 | `test_prediction_trace.py`, `test_artifact_integrity.py`, `test_public_api.py`, `test_predict_schema.py` | 1968 passed, 0 failed |
| ent-contract-py1 | e37fe5bda | contract tests, `test_public_api.py`, `test_error_codes.py`, `test_data_doctor_api.py` | 1973 passed, 6 failed (same 6 in `test_error_codes.py`, none mention `contract_`) |

Pre-existing on the int21 base, not touched: 6 failures in `test_error_codes.py` (`genai_online_*`, `scale_*` orphan strings; non-literal codes in `modes.py`, `recipes.py`, `autofe_plus.py`).

## 3. NOT verified

- ent-errors, ent-dryrun, ent-estimate, ent-rundiff: tests written, never ran (rig queue over 15 minutes; each agent cancelled its own run). `ruff` unchecked.
- ent-errors: test only covers `to_api_error`; no end-to-end tampered-pkl predict. `scale/batch.py` and `agents/package_loader.py` still unpickle without the integrity check.
- ent-rundiff: `dataset_stats` in the run snapshot may not exist (dataset diff silently skipped); the cross-workspace endpoint test may be skipped if `/auth/register` is absent.
- ent-estimate: history only from completed runs with inline data; most workspaces get the heuristic.
- ent-contract: on sampled frames the stale-data check uses the newest date in the sample.
- Migration `a8c2e4f6b1d3` ran only as part of the suite (no separate upgrade/downgrade test).
- `apps/site` `npm run build` never run for the two new docs pages.
- All wave branches above: no test ran.

## 4. Migrations

| Revision | down_revision | Branch |
|---|---|---|
| a8c2e4f6b1d3 | f7d2b4a6c8e1 | enterprise (prediction_logs audit columns) |
| b3d5f7a9c1e2 | a8c2e4f6b1d3 | leaderlock (epoch column on `scheduler_leases`) |
| d5b7c9e1a3f0 | a8c2e4f6b1d3 | bi-semantic |
| c4e6a8b0d2f1 | a8c2e4f6b1d3 | analyst-dash |
| c4e8a2d6f0b7 | a8c2e4f6b1d3 | bi-rls |
| c4e6a8b0d2f1 | a8c2e4f6b1d3 | analyst-sql (SAME revision id as analyst-dash: collision, one must be renamed) |
| c4e6a8b0d2f5 | a8c2e4f6b1d3 | analyst-pivot |
| d5f7a9c1e3b5 | a8c2e4f6b1d3 | analyst-reports |
| d3a7c1e5b9f2 (planned, not created) | a8c2e4f6b1d3 | agentcore |
| llmbase | not recorded here | read its report; may carry a merge migration |

All wave migrations hang off `a8c2e4f6b1d3`: integrating them needs one Alembic merge migration (several heads).

## 5. New environment variables / dependencies

- `PYCARET_ARTIFACT_REQUIRE_SIGNATURE=true` refuses unsigned model files (default off, so older models still load).
- `PYCARET_LEADER_REDIS_URL`, `PYCARET_SCHEDULER_LEASE_RENEW_SECONDS` (leaderlock).
- Rotating the server secret (`jwt_secret`) invalidates every artifact signature (documented).
- New dependencies: none in any branch so far.

## 6. Expected merge conflicts

- `apps/web/src/i18n/locales/{en,es}/errors.json`: errors, estimate, contract, dashboards, bi-rls.
- `services/api/pycaret_server/api/runs.py`: estimate and rundiff (same file, adjacent routes).
- `api/deployments.py` and `serving.py`: dryrun with enterprise's `_trace_fields`; errors touches `serving_ops/gateway.py` and `request_errors.py`.
- `app.py`, `openapi.py`, `config.py`, `tests/_error_codes.py`, `db/models.py`, `apps/site/lib/docs/nav.ts`: contract and every wave branch.
- Alembic: parallel heads (section 4) and a DUPLICATE revision id `c4e6a8b0d2f1` in analyst-dash and analyst-sql; rename one before merging.
- Gitignore trap: any new directory named `artifacts/` is silently ignored.

## 7. Roadmap (phases 1-6)

1. Security and traceability: artifact signatures (done), coded integrity error (ent-errors), `trace_id` (done), Postgres RLS on tables with `workspace_id`, sandboxed pickle loading (same pattern as `onnx_sandbox`), registry stage machine (Draft, Staging, Production, Archived) with one-click rollback, per-job CPU/memory/time limits.
2. Diagnosis and cost: Run Diff (ent-rundiff), estimator (ent-estimate), Smart Retrain (full, incremental or keep), per-project budgets with brake, cost accounting per tenant.
3. Agent-ready endpoints and bundles: per-model tool manifest, enriched prediction (confidence, top features, out-of-range), dry-run (ent-dryrun), self-contained bundles.
4. Drift and sharing: drift playbooks with `Degraded` state, shadow/replay with redaction, executive snapshots.
5. Data engineering: unified catalog with dataset-version and commit lineage, data contracts (ent-contract) plus freshness SLAs, streaming connectors (CDC, Kafka), declarative ETL with retries and backfill.
6. Data-science experience: vision phase 2 (detection, segmentation, box/mask labeling, GPU fine-tuning via agents or k8s), nested runs, autologging, SDK tracking client, remote editor.

Research behind the next waves: `handoff/research/agents-bi-2026-12-13/` (`agents-orchestration.md`, `bi-competitors.md`). Prerequisites for agents: scheduler leader lock (leaderlock) and genaiops/ragops integrated (llmbase).

## 8. ANALYST proposal (full)

Goal: data analysts stop paying BI subscriptions. Clean-room: follow market patterns, copy no code, text or UI. Evaluation accounts get every feature with volume caps (PlanLimits).

1. Dashboard builder: versioned panels (kpi, table, bar, line, pie, text) bound to governed metrics or saved query plans, global filters, read-only share link.
2. SQL editor and visual query builder: read-only SQL through `sql_guard`, saved parameterized queries (bound, never interpolated), schema explorer.
3. Scheduled reports and threshold alerts: email (HTML + CSV) and signed webhook, run history, send now, alert with cooldown; `ReportSource` seam so dashboards plug in later.
4. Pivot tables and exploration: pivot spec with date bucketing, top-N with other, totals, percentages; segment compare, cohorts, funnels; governed metrics as measures.
5. Semantic model: entities, relationships, calculated measures with time intelligence, hierarchies (no DAX-style filter-context language).
6. Viewer row security and embedding: mandatory filter inside the executor, fail closed, "view as", drill-through, cross-filter specs, signed expiring embed tokens with allowed parent origins.
7. Remaining gaps after those: scheduled refresh of external connectors with failure alerts, themes and templates, mobile view.

Owner decision on record: the 2026-12-09 "no BI" call was revisited on 2026-12-13 ("si confirmo"); BI stays light and tied to the ML loop unless the owner says otherwise.

Order recommended: dashboards, SQL, reports, pivots, then semantic model and RLS. Tests of every branch must be run by the integrated campaign, not per branch, given the shared rig.
