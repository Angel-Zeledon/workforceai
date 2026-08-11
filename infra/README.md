# `infra/` — deployment infrastructure

Everything non-source-code needed to ship PyCaret Control Plane.

```
compose.yml                 # ← repo root: the dev stack (api + web, SQLite)
infra/
├── docker/                 # images + the production stack
│   ├── Dockerfile.api      # FastAPI backend image (also runs migrate + worker)
│   ├── Dockerfile.ui       # React frontend image (nginx)
│   ├── docker-compose.prod.yml  # production stack: Caddy/TLS, Postgres,
│   │                            # Redis, MinIO, standalone worker
│   ├── Caddyfile           # TLS terminator config (mounted into caddy)
│   ├── .env.example        # template for infra/docker/.env
│   ├── docker-entrypoint.sh  # persists a generated Fernet key when none
│   │                         # is supplied; prod supplies one, so it no-ops
│   └── nginx.ui.conf       # nginx config baked into the UI image
├── helm/                   # Kubernetes chart — present, never deployed
│   ├── README.md
│   └── pycaret/            # Chart.yaml, values.yaml, 5 templates
└── terraform/              # one-click cloud modules (V2 stubs)
    ├── aws/
    ├── gcp/
    └── azure/
```

Two Compose stacks, deliberately separate. `compose.yml` at the repo root is
the "git clone && docker compose up" path and is intentionally
single-process: SQLite, local-filesystem artifacts, runs executed in the API
process. `infra/docker/docker-compose.prod.yml` is the multi-service one.

## Dev compose

```bash
docker compose up --build            # from the repo root — compose.yml
# → http://localhost:3020
```

Two services (`api`, `web`). nginx in the `web` image reverse-proxies `/api`
and the runs WebSocket to the API container, so the browser sees a single
origin. State (SQLite DB, uploaded CSVs, fitted `.pkl` files, the generated
Fernet key) lives in the `pycaret-data` volume; `docker compose down -v`
wipes it.

## Production compose

```bash
cp infra/docker/.env.example infra/docker/.env   # then fill it in
docker compose -f infra/docker/docker-compose.prod.yml up --build -d
# → https://$PYCARET_DOMAIN
```

Nine containers: `caddy` (the only one publishing ports — 80/443),
`web`, `api`, `worker`, `postgres`, `redis`, `minio`, plus two one-shots
(`migrate` running `alembic upgrade head`, and `minio-bootstrap` creating the
bucket). `api` and `worker` gate on `migrate` completing successfully, so an
empty database cannot serve traffic.

**Configuration.** Compose reads `.env` from the compose file's own
directory, i.e. `infra/docker/.env`, **not** the repo root. The names in it
are host-side substitution variables and are not always the application
setting they become — `PYCARET_S3_ACCESS_KEY` is mapped to both
`MINIO_ROOT_USER` (for MinIO) and `PYCARET_STORAGE_ACCESS_KEY` (for the API)
so the two cannot drift. Five have no default and Compose refuses to render
the file without them:

| Variable | Why |
|---|---|
| `PYCARET_PG_PASSWORD` | Postgres superuser password and half the `DATABASE_URL` |
| `PYCARET_S3_ACCESS_KEY` | MinIO root user + the API's S3 access key |
| `PYCARET_S3_SECRET_KEY` | MinIO root password + the API's S3 secret (min. 8 chars) |
| `PYCARET_JWT_SECRET` | Token signing key; the dev default is rejected under `PYCARET_ENVIRONMENT=prod` |
| `PYCARET_SECRETS_KEY` | Fernet key for credentials at rest; **not** auto-generated in prod |

Optional, with defaults: `PYCARET_DOMAIN` (`localhost`),
`PYCARET_ACME_EMAIL`, `PYCARET_PG_USER`/`PYCARET_PG_DB` (`pycaret`),
`PYCARET_S3_BUCKET` (`pycaret-artifacts`), `PYCARET_VERSION` (`local`, the
image tag). Full commentary, including the generation command for each
secret, is in `infra/docker/.env.example`.

**TLS.** `caddy` terminates TLS and proxies to `web`. `PYCARET_DOMAIN` drives
issuance: a public hostname takes the Let's Encrypt path (ports 80 and 443
must be reachable and DNS must already resolve), `localhost` uses Caddy's
internal CA. Certificates persist in the `caddy-data` volume — keep it, or
every `up` re-issues and burns the Let's Encrypt rate limit.

> **Verified how far.** The stack was run end to end on 2026-08-10 with
> `PYCARET_DOMAIN=localhost` and Caddy's internal CA: migrations at head,
> a run executed by the standalone `worker` through Redis, the artifact in
> MinIO, the download streaming back byte-identical. **Let's Encrypt
> issuance has never been exercised** — the public-domain path is verified
> by configuration review only. Full log:
> `docs/superpowers/plans/2026-08-10-prod-compose-smoke-results.md`.

**The API image needs its extras.** `Dockerfile.api` installs
`--extra prod` (`pycaret-server[postgres,s3,redis]`). Without it the image
has neither `psycopg`, `boto3` nor `redis` and cannot run any of the four
backends this stack selects.

**MinIO's console is not published.** Reach it over an SSH tunnel
(`ssh -L 9001:localhost:9001 <host>`) or with `docker compose exec`.

## Helm

`infra/helm/pycaret/` is a real chart — `Chart.yaml`, `values.yaml` and five
templates (`api-deployment`, `web-deployment`, `worker-deployment`,
`dependencies`, `ingress`, plus `_helpers.tpl`). It is **not a stub**, but it
has never been installed against a cluster, linted in CI, or verified in any
way. Treat it as a starting point, not a supported deployment path.

## Terraform

`infra/terraform/{aws,gcp,azure}/` are V2 stubs.
