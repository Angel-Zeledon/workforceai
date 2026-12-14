# PyCaret Platform — install guide

Three supported install paths, in increasing order of operational
complexity:

1. **Single-process dev** — one-command, SQLite + local-fs, no Redis.
2. **Docker Compose** — full stack on one host (Postgres + Redis + local artifact volume).
3. **Kubernetes via Helm** — production self-host.

All three serve the same UI and expose the same API. Pick by audience.

---

## 1. Single-process dev (10 seconds)

```powershell
pip install pycaret-server
pycaret-server init             # writes ./data/.env + applies migrations
pycaret-server serve            # API at http://localhost:8020
```

Open <http://localhost:3020> for the UI (run `npm run dev` from
`apps/web` for live reload, or use the bundled web image).

- **DB**: SQLite at `./data/pycaret.db`.
- **Artifacts**: `./data/artifacts/`.
- **Queue**: in-process; no Redis required.
- **Object store**: local-fs; URIs stored as `file:///…`.

Reset to a clean state with:

```powershell
pycaret-server migrate --reset-dev
```

---

## 2. Docker Compose (production-shaped, one host)

```powershell
docker compose -f infra/docker/docker-compose.prod.yml up --build
```

Brings up:

| service     | role |
|-------------|------|
| `caddy`     | TLS, the only service publishing ports (80/443) |
| `site`      | static landing (apex domain, `PYCARET_SITE_DOMAIN`) |
| `learn`     | static lessons (`PYCARET_LEARN_DOMAIN`, optional) |
| `web`       | React UI (app domain, `PYCARET_APP_DOMAIN`) |
| `api`       | FastAPI backend |
| `worker`    | job worker (health: Redis ping + DB `SELECT 1`) |
| `postgres`  | production DB |
| `redis`     | queue + pub/sub |

Artifacts are stored on the `artifacts` named volume (shared by api and
worker, owned by uid 10001). There is no bundled object store: `minio/minio`
and `minio/mc` can no longer be pulled from Docker Hub. To use S3 or an
S3-compatible endpoint, add `-f infra/docker/docker-compose.s3.yml` and set
`PYCARET_S3_*` (see `infra/docker/.env.example`).

Copy `infra/docker/.env.example` to `infra/docker/.env` and set at least:

```powershell
PYCARET_PG_PASSWORD=...
PYCARET_JWT_SECRET=...
PYCARET_SECRETS_KEY=...        # Fernet key
PYCARET_SITE_DOMAIN=example.com        # landing (optional)
PYCARET_LEARN_DOMAIN=learning.example.com  # lessons (optional)
PYCARET_APP_DOMAIN=app.example.com     # the app; also CORS + public base URL
```

A legacy `.env` with only `PYCARET_DOMAIN` still works: the app is served there.

Volumes (`postgres-data`, `redis-data`, `artifacts`) persist across
`docker compose down`; `docker compose down --volumes` wipes them.

### Shared host (existing reverse proxy)

If another proxy already owns ports 80/443, skip the bundled Caddy and
attach `web` and `site` to that proxy's Docker network:

```bash
docker network ls   # find it; set PYCARET_PROXY_NETWORK in infra/docker/.env
docker compose -f infra/docker/docker-compose.prod.yml \
               -f infra/docker/docker-compose.shared-host.yml \
               up --build -d postgres redis migrate api worker web site
```

Point the proxy at `pycaret-site:8080` (apex) and `pycaret-web:8080` (app).
Naming the services leaves `caddy` out. Keep `PYCARET_TRUST_FORWARDED_FOR`
hops in mind: the compose default (`2`) assumes caddy then the web nginx; a
different proxy chain may need a different `PYCARET_FORWARDED_FOR_HOPS`.

---

## 3. Kubernetes via Helm

Prereqs: Kubernetes 1.27+, Helm 3.12+, an ingress controller, a
cert-manager `ClusterIssuer` (default config assumes `letsencrypt-prod`),
and a default StorageClass.

```powershell
# Create the required secrets up front.
kubectl create namespace pycaret
kubectl -n pycaret create secret generic pycaret-jwt --from-literal=secret="$(openssl rand -base64 48)"
kubectl -n pycaret create secret generic pycaret-encryption --from-literal=key="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
kubectl -n pycaret create secret generic pycaret-postgres --from-literal=password="$(openssl rand -base64 24)"
# S3 credentials (keys accessKey + secretKey), used with externalS3:
kubectl -n pycaret create secret generic pycaret-s3 --from-literal=accessKey=... --from-literal=secretKey=...

# Install the chart.
helm install pycaret ./infra/helm/pycaret \
    --namespace pycaret \
    --set global.domain=app.example.com \
    --set externalS3.endpoint=https://s3.amazonaws.com \
    --set externalS3.bucket=my-pycaret-bucket \
    --set externalS3.credentialsSecretRef.name=pycaret-s3
```

`minio.enabled` is `false` by default: the upstream `minio/minio` image is no
longer pullable from Docker Hub. Enable it only after pointing
`minio.image.repository` / `tag` at an image you can pull. To also serve the
landing page, add `--set site.enabled=true --set global.siteDomain=example.com`
(image `ghcr.io/pycaret/pycaret-site`, built from `infra/docker/Dockerfile.site`).

After install:

- API at `https://app.example.com/api/v1/healthz`.
- UI at `https://app.example.com/`.

### Bring-your-own dependencies

Point at a managed Postgres / Redis / S3:

```powershell
helm install pycaret ./infra/helm/pycaret -n pycaret \
    --set postgres.enabled=false \
    --set externalPostgres.url=postgresql+psycopg://user:pass@host:5432/db \
    --set redis.enabled=false \
    --set externalRedis.url=redis://host:6379/0 \
    --set externalS3.endpoint=https://s3.amazonaws.com \
    --set externalS3.bucket=my-pycaret-bucket \
    --set externalS3.credentialsSecretRef.name=pycaret-s3
```

### GPU worker pool (Phase 14)

Spin up a second `worker` Deployment listening on the `gpu` queue:

```powershell
helm install pycaret-gpu ./infra/helm/pycaret -n pycaret \
    --set api.replicaCount=0 \
    --set web.replicaCount=0 \
    --set postgres.enabled=false \
    --set redis.enabled=false \
    --set minio.enabled=false \
    --set worker.replicaCount=2 \
    --set worker.queues=gpu \
    --set worker.resources.limits."nvidia\.com/gpu"=1
```

Submit a Run with `setup_params.queue=gpu` and the GPU workers pick it
up while the default-queue workers stay idle.

---

## Airgapped install

A future cut ships a tarball with every image preloaded + a wheelhouse
of every Python wheel. Until then, use the standard
`docker save <image> | gzip > image.tar.gz` flow + `pip download` of
the `pycaret-server` requirements.

---

## What's next

- [`OPERATIONS.md`](OPERATIONS.md) — backup, upgrade, observability.
- [`docs/revamp/PHASES.md`](docs/revamp/PHASES.md) — the phase roadmap.
