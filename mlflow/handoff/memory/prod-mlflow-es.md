---
name: prod-mlflow-es
description: "Production deploy of PyCaret Studio v2 at mlflow.es / app.mlflow.es on the owner's shared VPS — layout, access, gotchas"
metadata:
  node_type: memory
  type: project
  originSessionId: 03f81c84-5fab-4133-9bb8-93497addebc6
  modified: 2026-11-16T00:32:18.113Z
---

Production since 2026-11-15 on the owner's shared VPS 179.236.228.223 (Ubuntu, also hosts StockAI/faro, WorkforceAI, portfolio — never touch their containers).

- **URLs:** landing `https://mlflow.es` (static export of `apps/site`, nginx service `site`), app `https://app.mlflow.es` (web + API). DNS is in the owner's Hostinger account (A `@` and `app` -> the VPS IP).
- **Access:** SSH key `~/.ssh/mlflow_es_ed25519` as root. Secrets (DB, JWT, Fernet, admin login) only in `~/.mlflow-es-deploy/` on the owner's PC — not in the repo. Admin account `admin@mlflow.es`.
- **Layout:** `/opt/mlflow-es/` — `compose.yml` (standalone, project `mlflow-es`: postgres, redis, migrate, api, worker, web, site), `.env`, `dc.sh` (compose wrapper), `src/` (git archive of the deployed commit, see `DEPLOYED_COMMIT`), `site-out/`, `backup.sh` + nightly cron 03:50 UTC, `RESTORE.md`.
- **Ingress:** the shared `faro-caddy-1` serves `/opt/workforceai/caddy/mlflow.caddy`, reaching our containers over docker network `mlflow-edge`. If faro-caddy is recreated it loses mlflow-edge (all 3 sites 502); a cron /opt/mlflow-es/ops/ensure-edge.sh (every minute) now re-attaches it automatically.
- **Gotchas:** MinIO images are gone from Docker Hub, so artifacts use a local volume; the artifacts volume must be owned by uid 10001 (fixed in Dockerfile.api from 1ae6387b). Deploy = git archive -> rebuild api/web -> `./dc.sh up -d`; take `backup.sh` first when migrations change.
- Public sign-up is disabled until the remaining security packages land. Owner was told to rotate the root password (it was pasted in chat).

Related: [[studio-v2-effort]], [[owner-preferences]]

2026-11-23: prod at e882bf73 (= local `main`, fast-forwarded from feat/studio-v2 on the owner's order). Remotes since 2026-11-23: `origin` = private github.com/Angel-Zeledon/mlflow (owner told us to push main), `upstream` = public pycaret (push URL disabled, never push there). Deploy recipe that works: git archive -> scp -> `docker build -f infra/docker/Dockerfile.{api,ui}` as `:rc-<sha>` on the VPS, rehearse migrations on a scratch DB restored from the backup, `backup.sh`, tag `:studio-v2`, `./dc.sh up -d migrate api worker web`. Landing/learn: build Dockerfile.site / Dockerfile.learn (with `--webpack`) on the VPS and docker cp `/usr/share/nginx/html` into site-out/learn-out (local builds and uploads are very slow). Demo is enabled; Google login ON since 2026-11-23 (existing accounts only while sign-up is closed); ONVO ON in TEST mode (Pro 99 USD, Team 399 USD monthly; env in /opt/mlflow-es/billing.env; license 20,000 USD stays via sales).

2026-11-24/29: test rig on the VPS (no local tests: PC has ~2 GB free): ledger scripts vpspy.sh/vpsci.sh (lane 1, ci.lock, agents) and vpspy2.sh/vpsci2.sh (lane 2, ci2.lock, low cpu-shares, controller); vpsqa.sh = isolated api+web+Chromium stack, specs in ledger qa-rig/. flock queue was not FIFO; since 2026-12-06 lane.sh is a FIFO ticket queue (/opt/mlflow-es/q) over ci.lock/ci2.lock (VPS has only 4 CPUs shared with StockAI, so ~10+ agents means hours of queue). Images mlflow-pytest:base and mlflow-pw:base come from /opt/mlflow-es/pytest-img and pw-img Dockerfiles; between 11-24 and 11-29 someone pruned all non-running images (rollback tags included), so rebuild them and re-tag prev-<sha> before each deploy. Owner approved (11-24) DNS notebooks.mlflow.es (created) and ONE notebooks block in /opt/workforceai/caddy/mlflow.caddy; main is pushed to origin after deploys (at 6b448280).

2026-12-07: owner (relayed by the StockAI session) briefly STOPPED all mlflow test runs on the shared VPS: our 2 lanes pushed load to 14-17 and made StockAI production trainings 15x slower. Launcher scripts in the ledger are stubbed (originals in scripts-paused/), marker /opt/mlflow-es/TESTS-PAUSED. Do not run tests on the VPS again unless the owner says so. Deploys (image builds) still need care: build at quiet times. The PC "~2 GB free" is RAM (15.7 GB total), not disk (271 GB free); local Docker Desktop + WSL exist, 8 logical CPUs.
2026-12-07 later: owner said "usa el VPS igual" -> tests back on the VPS with ONE lane only (lane.sh ci only, backup lane.sh.bak-2lanes). Keep it to one lane; ask before adding a second.
