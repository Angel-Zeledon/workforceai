# Redeploy 2ac601ea - report (2026-11-22)

Status: DONE (live, verified).

## App
- backup.sh first: backups/db-20261122-0629.dump + artifacts-20261122-0629.tgz.
- git archive 2ac601ea -> src (old tree kept as src.prev; older src.prev.nov16 untouched). Images tagged pycaret-api:prev-c8884d1f and pycaret-web:prev-c8884d1f, then built api and web one at a time (docker build -f infra/docker/Dockerfile.{api,ui} from src root, tags :studio-v2).
- ./dc.sh up -d: migrate ran, "migrated ... to revision head" (no new migrations). api/worker/web/postgres/redis/site all healthy. compose.yml/.env unchanged; PYCARET_MCP_ENABLED not set.
- app.mlflow.es: /healthz, /login, deep link /projects/1/runs/abc, /api/docs, /api/v1/openapi.json all 200; OpenAPI info.title = "mlflow API". No credentials used.
- api/worker logs: no error/traceback lines. DEPLOYED_COMMIT = 2ac601ea.

## Landing
- git archive 2ac601ea apps/site in scratch dir, real npm ci, npm run build (static export OK). Swapped site-out atomically (site-out.prev kept), ./dc.sh restart site.
- mlflow.es 200; served CSS has 0 prefers-color-scheme:dark; /favicon.svg, /favicon.ico, /brand/* 200.
- favicon.svg sha256 changed f965dbc71b466612... -> f2bcc5281bff3ad9...; new file has 2 <path> elements (stacked ml/flow), no groups.
- www.mlflow.es 308; angelzeledon.com, app.workforceai.es, workforceai.es 200.

## Rollback material kept
src.prev, site-out.prev, images :prev-c8884d1f. Nothing outside /opt/mlflow-es touched.

## Hotfix 7133e58a (2026-11-22)

Status: DONE (live, verified). Commit 7133e58a (branch prod-hotfix-ee50) = 2ac601ea + engine fix (custom preprocessing steps' get_feature_names_out). No migration, no new deps; web/site untouched.
- backup.sh first: backups/db-20261122-1256.dump + artifacts-20261122-1256.tgz.
- git archive 7133e58a -> src; previous tree (2ac601ea) kept as src.prev; the older c8884d1f tree moved from src.prev to src.prev.c8884d1f (src.prev.nov16 untouched).
- Image pycaret-api:studio-v2 tagged :prev-2ac601ea before rebuild. compose.yml has no build section, so built with docker build -f infra/docker/Dockerfile.api -t pycaret-api:studio-v2 (log: build-api-hotfix.log, 0 errors) instead of ./dc.sh build.
- ./dc.sh up -d api worker: migrate no-op, api and worker healthy; app.mlflow.es /healthz and /readyz 200; no error/traceback in api/worker logs. DEPLOYED_COMMIT = 7133e58a.
- Fix check inside the running worker (synthetic data, no customer data): _fit_experiment_from_payload with date_extraction + drop_columns + one_hot_encoding + frequency_encoding steps, then create_model("dummy"): no exception, metrics present, transformed columns unique (state, party_x, party_y, num, when). No user run relaunched.
- Rollback: tag pycaret-api:prev-2ac601ea back to :studio-v2 + restore src.prev, then ./dc.sh up -d api worker.
