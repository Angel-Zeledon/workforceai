# Handoff: mymlflow Studio v2 — ready to deploy (2026-12-14)

Everything planned is built, integrated and merged to `main` (from `feat/studio-v2-int22`, INT22c). The next session (owner's other machine) only **deploys and tests in production**.

## PROMPT (paste this)

> Continúa mymlflow (Studio v2). Responde en español. Tienes permiso de todo; usa agentes según la dificultad (haiku mecánico, sonnet features, opus solo integración/seguridad) para no quemar tokens.
> 1. `git fetch --all && git checkout main && git pull`.
> 2. Lee `handoff/NEXT-SESSION.md` completo, copia `handoff/memory/*.md` a tu carpeta de memoria del proyecto y respeta las decisiones del dueño (memoria + `handoff/ledger/decisions-2026-12-*.md`).
> 3. Haz el deploy a producción siguiendo §Deploy, con backup y ensayo de migraciones primero. Después prueba en producción la lista §Pendiente en prod y corrige lo que falle.

## What changed since prod (prod = bb5097d5, Alembic head e8b2d4f6a1c3)
- Full product description: `handoff/product/PRODUCTO-COMPLETO.md`.
- Integration reports: `handoff/ledger/task-int22-report.md` (INT22, INT22b, INT22c). Per-branch reports: `handoff/ledger/task-*-report.md`. Release notes: `handoff/ledger/release-notes-int21.md`. Deps + licenses: `handoff/ledger/deps-int21.md` (all MIT/BSD/Apache).
- Alembic: one linear chain, 129 revisions, head `033c7586aaf7`; upgrade/downgrade/upgrade from `e8b2d4f6a1c3` verified on Postgres 16 and SQLite.
- Safety run (INT22c, Docker): web tsc + eslint + build green; site + learn typecheck/build green; 350 Python files compile; 1,778 routes RBAC-classified; guard pytest 356/0; `create_app()` boots, `/healthz` + `/readyz` 200.

## Deploy (owner machine)
Recipe: `handoff/memory/prod-mlflow-es.md` (git archive → scp → build `infra/docker/Dockerfile.{api,ui}` as `:rc-<sha>` on the VPS → rehearse migrations on a scratch DB restored from backup → `backup.sh` → tag → `./dc.sh up -d migrate api worker web`; site/learn via Dockerfile.site / Dockerfile.learn + docker cp). VPS is shared: never touch other projects' containers; build at quiet times; pin previous images with stopped `keep-` containers (nightly prune).
Needs from the owner: SSH key `~/.ssh/mlflow_es_ed25519`, `~/.mlflow-es-deploy/` secrets, and the **labs domain** (brand merge: mymlflow is the brand, this ML lab moves under `labs.<domain>`, see `handoff/memory/brand-merge-workforce.md`) → update hostnames, CORS, SSO domains, email links, PWA manifest scope/start_url.
Env vars (full list of 600+ new settings with safe defaults: `handoff/ledger/env-vars-int22.md`):
- `PYCARET_EVALUATION_MODE=true`, `PYCARET_SSO_ALLOWED_DOMAINS=<owner value>`, `PYCARET_EVIDENCE_SIGNING_KEY=<new Ed25519 key>`, keep `PYCARET_JWT_SECRET` unchanged (rotating it invalidates artifact signatures).
- `PYCARET_WEBAUTHN_RP_ID=<labs host>`, `PYCARET_WEBAUTHN_ORIGINS=https://<labs host>`, `PYCARET_MFA_REQUIRED` (decide), `PYCARET_SCHEDULER_ENABLED=true`, `PYCARET_LEADER_REDIS_URL` + `PYCARET_FEATURE_REDIS_URL` (redis), `PYCARET_NOTEBOOK_SERVER_ORIGIN` if notebook servers are on.
- Heavy/optional switches (off by default): `PYCARET_COLLAB_ENABLED` (needs ONE API worker), `PYCARET_FLEET_AUTOSCALER_ENABLED`, `PYCARET_GATEWAY_CACHE_ENABLED`, `PYCARET_MODEL_UPLOAD_PICKLE=sandbox|off`, `PYCARET_ARTIFACT_REQUIRE_SIGNATURE` (keep false until old models are re-signed).
Post-deploy: statuspage hairpin probe, healthcheck cron, pin previous images.

## Pendiente en prod (owner decision: "sin pruebas, pruebas en prod")
Full aggregated list: `handoff/ledger/task-int22-report.md` § INT22c "Pending in prod". Highlights:
- Web vitest for every wave-2/3 branch (only tsc/eslint/build ran). Click through persona homes + nav, catalog, dashboards/SQL/Explore/semantic/scheduled reports, row security + embeds, inbox/approvals, agents, model upload, PWA install/offline, onboarding, science workbench, collab notebooks, learn tracks.
- Cloud/live paths only faked: cloud connectors, deploy targets (KServe/SageMaker/Azure ML/Vertex/Cloud Run), K8s pod logs + autoscaler, pgvector RAG sources, S3/GCS/Azure document sources, live web crawl, cross-encoder reranker.
- Collab notebooks: open one browser notebook in two sessions (Yjs adapter tested only against a fake).
- MLflow-client conformance: 3.x all green; 2.x rerun pending.
- Postgres-only: entity-graph full-text/pg_trgm search.

## Deferred by the owner (after deploy)
- Responsive polish (~130 wide tables → `ResponsiveTable`; phone layouts for monitoring/inbox/approvals) and ui-review "Open" items (`handoff/ledger/ui-review-findings.md`).
- Follow-ups in `handoff/ledger/progress.md` (agent LLM calls through the gateway for real costs, multi-agent, glossary pages listing restricted dataset names, per-pivot calculated columns, Sheets user OAuth; SFTP/Db2 have no permissive client).

## Test rig
`handoff/testrig/` (Docker only): `run-py.sh`, `run-node.sh`, `campaign.sh`, `services.sh`, `slot.sh` (MAXSLOTS 4, MAXNODE 2), `extras.sh`.

## Cross-session
The WorkforceAI session (products merging under the mymlflow brand) added the learn course `ai-agents-for-data-teams` (integrated); it waits for the owner's decision on the merged app's domain/routes before linking lessons to screens.
