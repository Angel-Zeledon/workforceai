# Report: w2 api-ui-rest (2026-12-14)

Branch `feat/w2-api-ui-rest`, base a889e593e (INT22b). `feat/studio-v2-int22` is at e96d35a25, an ancestor of the base, so the closing merge was a no-op. No migration (`cb99a24d08f8` unused), no new route, no new cap.

## Audit: API routes against web clients
Method: every `@router.<verb>` of `services/api/pycaret_server` (1,550 routes by static scan) matched against the path templates of `apps/web/src` (script not kept; a first pass by prefix gave about 360 candidates, a second pass by the last path segment after the last parameter gave about 85, each of those checked by hand against its router and the web code). Many candidates were false positives (paths built from a base such as `${base(t)}/preflight`, or routers with their own prefix). Verified already covered: backtest pre-flight (used by `BacktestPanel`), ownership transfer accept/decline (`TransferBanner`, `/workspace-transfers`), `reason-codes/*`, `ui-state`, `my-state`, `opt-outs`, `action-rules` deliveries, `onnx/support`, `predict-async`, ragops routes, semantic-model validate / query / import-metrics, transforms routes.

### Had no screen, now covered
| Route | Where |
|---|---|
| `GET /backtests/limits` | Backtest panel, "What this check needs" |
| `GET /runs/{r}/trials/{t}/fairness/summary` | Trial, Fairness tab, "Summary for reports" (+ JSON download) |
| `GET /deployments/{id}/fairness-checks` | Fairness monitor card, history with load more |
| `GET /runs/{r}/trials/{t}/agent-artifacts` (+ `/download`) | Trial, Artifact tab |
| `GET /scale-datasets/{id}/profile` | Large data card, column statistics |
| `POST /data-sources/{id}/scale/pushdown-preview` | Large data card, push-down builder with SQL |
| `POST /scale-datasets/{id}/training-sample` | Large data card, "Draw the training sample" |
| `POST /scale-datasets/{id}/prepare`, `.../register` | Prepare data page ("Run at scale", then "Register as a data source"); partitioned batch card registers its output |
| `POST /finetune/jobs/{id}/deploy`, `.../evaluate`, `GET /foundation-models/lookup` | Fine-tune panel dialogs and hub lookup |
| `GET /trials/{id}/explain` | Trial overview, stored importance and overfit signal |
| Run estimate | Pipeline studio, Train stage (`RunEstimateCard` through a new `estimate` slot of `ReviewStage`) |
| DE-8 `python` step `output_dataset` | step form group, run view link, `pipedag/dataset_output.py` |
| `GET /workspaces/{id}/audit-chain/verify` | Audit log page |
| `GET /workspaces/{id}/validation-overrides` | Settings, Model validation |
| `GET /workspaces/{id}/validation/summary` | Top of Datasets, data quality overview |
| `GET /workspaces/{id}/rls/me` | Settings, Security |
| `GET /deployments/{slug}/tool-manifest` | Deployment overview, agent tool card |
| `GET /notebooks/{id}/export.py` | Notebook row menu |
| `DELETE /external-deployments/{id}/key` | Monitor tab, "Revoke key" |
| `PUT` / `DELETE /workspaces/{id}/compute/serving/{runtime}` | Serving runtime card, compute pool picker (adds `compute_pool_id` to the runtime payload) |

### Left without a screen on purpose (protocol, SDK or duplicates)
- Agent and worker protocols: `/agent/*`, `/agent/notebooks/*`, `/agent/scale/*`, `/agent/work/*`, `/auth/device/*`, `/notebook-servers/{id}/enter`, `.../ssh-ticket` (CLI ssh-proxy), `.../proxy`.
- HPO SDK loop: `/optimization-studies/{id}/ask`, `/optimization-trials/{id}/report|tell`. External studies are driven from code.
- Tracking client routes: `/tracking/runs/{id}/log-batch|params|finish`, `/tracking/models/{id}/finalize|model-package`, the whole `/api/2.0/mlflow*` compat surface.
- Public, token and webhook routes: `/c/{token}`, `/f/{token}`, `/s/{token}`, `/p/{token}.csv`, `/embed/*`, `/public/*`, billing webhooks, `/orchestration/hooks`, `/llm/v1/*` public agent routes, SCIM, SAML ACS/SLO, `/integrations/excel/*`, `/healthz`, `/readyz`, `/v1/*` runtime, `/inference/*`.
- Duplicates of a covered feature: `POST /deployments/{id}/actuals` and the external `actuals`/`predictions` ingestion (the ground-truth routes and the monitor key cover them), `GET /agent-tools` and `/agent-tools/{slug}` (the tool card shows the manifest of one deployment), `validation-reports/{id}/report.json` (the PDF has a screen), `validation/rule-types` (the rule form lists the types from the client).
- `GET /workspaces/{id}/billing/*`, `/billing/onvo/*`: owner billing flows, outside DS/MLE scope and unchanged.

## Matrix rows
DE-8 (Python transform whose output becomes a dataset) PARTIAL to REAL for `python` steps; the `notebook` step has no `output_dataset` (the executed notebook is its artifact), so a notebook transform still stays a job artifact. Other screens close the "API without UI" notes of DS-8..29 / MLE rows already moved to REAL in wave 1 and do not change a row on their own.

## Seams and shared files
Touched outside the new files: `PipelineStudio.tsx` and `ReviewStage.tsx` (estimate slot), `PrepareData.tsx` (5 lines), `TrialDetail.tsx` (3 cards), `DeploymentDetail.tsx`, `Notebooks.tsx`, `MonitorTab.tsx`, `ServingRuntimes.tsx`, `AllDatasets.tsx`, `WorkspaceSecurity.tsx`, `WorkspaceAuditLogs.tsx`, `ValidationSettingsCard.tsx`, `FinetunePanel.tsx`, `FairnessMonitorCard.tsx`, `LargeDataCard.tsx`, `PartitionedBatchCard.tsx`, `BacktestPanel.tsx`, `StepForm.tsx` and `RunView.tsx` (orchestration), `api/serving.py` (+1 field), `pipedag/steps.py` (hook) and `catalog.py` (params). New namespace `restgaps` (en, es) registered in `i18n/resources.ts`; help tips added to `help/platform.json`, `help/runs.json`, `help/data.json`, `help/studio.json`. Coded errors `pipeline_output_*` are in the web `errors.json` (the server has no separate catalog).

## Tests
Not run yet: the rig is saturated by the integrated campaign (`c3-*`) and the other wave-2 packages, and both of my runs are still waiting for a slot (the runner archives the committed HEAD of the worktree when it gets one, so they test whatever is committed then).
- `w2-api-ui-rest-1` (pytest): `test_pipedag_dataset_output.py` (5 new tests), `test_pipedag.py`, `test_int21c_seams.py`, `test_serving_api.py`.
- `w2-api-ui-rest-2` (node, apps/web): `tsc --noEmit`, `eslint` on the touched folders and pages, `vitest` on `components/{restgaps,scale,backtest,finetune,agents,explain,fairness,serving,orchestration}`, `uxflow.test.tsx`, `src/i18n` (helpCoverage, catalogue mirrors), and the page tests of PrepareData, ServingRuntimes, Datasets, Notebooks, TrialDetail.i18n, WorkspaceSecurity.
Logs: `handoff/testrig/logs/w2-api-ui-rest-{1,2}.txt` (end with `EXIT rc`). Nothing in this package has been compiled or run yet, so expect first-run type or lint fixes (the forks that wrote the fine-tune, scale and DE-8 parts did not run anything either).

## Open
- No test seeds a real `TrackingFile` row plus object for DE-8; the success tests patch `_read_frame`.
- Fine-tune "Evaluate" offers only the exact-match and valid-JSON checks (the others need parameters); the eval run link goes to the LLM endpoints page because there is no route for one eval run.
- A viewer under row security gets an error line instead of the column statistics (route is closed to viewers by design).
