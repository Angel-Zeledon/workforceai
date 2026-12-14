# `infra/` — deployment infrastructure

Everything non-source-code needed to ship PyCaret Control Plane.

```
compose.yml                 # ← repo root: the dev stack (api + web, SQLite)
infra/
├── docker/                 # images + the production stack
│   ├── Dockerfile.api      # FastAPI backend image (also runs migrate + worker)
│   ├── Dockerfile.ui       # React frontend image (nginx)
│   ├── docker-compose.prod.yml  # production stack: Caddy/TLS, Postgres,
│   │                            # Redis, standalone worker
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

Containers: `caddy` (the only one publishing ports, 80/443), `site` (static
landing), `learn` (static lessons), `web` (UI), `api`, `worker`, `postgres`, `redis`, plus the one-shot
`migrate` (`alembic upgrade head`). `api` and `worker` gate on `migrate`
completing successfully, so an empty database cannot serve traffic. The
`worker` has its own healthcheck (Redis `PING` and DB `SELECT 1`).

**Two hosts.** `PYCARET_SITE_DOMAIN` (apex, e.g. `mymlflow.com`) serves the
landing; `PYCARET_APP_DOMAIN` (e.g. `labs.mymlflow.com`, mymlflow Labs) serves the app; the
optional `PYCARET_LEARN_DOMAIN` (e.g. `learning.mymlflow.com`) serves the lessons. CORS and
`PYCARET_PUBLIC_BASE_URL` are set to the app URL. With only the legacy
`PYCARET_DOMAIN` set, the app is served there as before.

**Domains (brand unification, 2026-12).** One brand, two independent products:
mymlflow Office (`office.mymlflow.com`, other repo) and mymlflow Labs (this repo's ML
platform, `labs.mymlflow.com`). `app.mymlflow.com` is now a static transition portal
(`apps/portal`, service `portal`, `PYCARET_PORTAL_DOMAIN`) that sends people to one of the two.
In Caddy the portal host serves only its own pages (`/`, `/es`, `/_next/*`, `/brand/*`, ...);
any other path (`/go/*`, `/login`, `/api/*`, `/w/*`, `/mcp`...) gets a 308 to the same path
and query on `PYCARET_APP_DOMAIN`, which keeps method and body, so old links, API
clients, SDKs and the Excel/Sheets add-ins keep working. Variables: `PYCARET_APP_DOMAIN`
(= Labs host), `PYCARET_PORTAL_DOMAIN`, `PYCARET_OFFICE_URL`; the portal build args are
`NEXT_PUBLIC_OFFICE_URL`, `NEXT_PUBLIC_LABS_URL`, `NEXT_PUBLIC_LEARN_URL`, `NEXT_PUBLIC_SITE_URL`.
The landing and learning builds keep `NEXT_PUBLIC_APP_URL`, now pointing at the Labs host.

Host-dependent settings to review when moving the app host from `app.` to `labs.`:

| Setting | Effect of the move |
|---|---|
| `PYCARET_CORS_ORIGINS`, `PYCARET_PUBLIC_BASE_URL` | Derived from `PYCARET_APP_DOMAIN` by the compose file; emailed links (verification, reset, invitations, reports) use the new host. Links already sent to `app.` are redirected by the portal (308). |
| `PYCARET_SSO_ALLOWED_DOMAINS` | These are e-mail domains of the users, not hosts: no change. Identity-provider callbacks (SAML ACS, Google OAuth redirect `/api/v1/auth/google/callback`) must be re-registered with the `labs.` host. |
| `PYCARET_WEBAUTHN_RP_ID` / `_ORIGINS` | Default RP ID is the host of `PYCARET_PUBLIC_BASE_URL`, so today it is `app.mymlflow.com`. A passkey is bound to its RP ID: after the move to `labs.` **passkeys and security keys already registered stop working** (users sign in with password/MFA code and register them again). A `labs.` origin cannot use `app.mymlflow.com` as RP ID. To avoid repeating this in any future move, set `PYCARET_WEBAUTHN_RP_ID=mymlflow.com` now (valid for any `*.mymlflow.com` origin) and `PYCARET_WEBAUTHN_ORIGINS=https://labs.mymlflow.com`; keys registered afterwards survive host changes under `mymlflow.com`. On-premise installs under their own domain are unaffected. |
| PWA manifest (`apps/web/public/site.webmanifest`) | `scope` and `start_url` are relative (`/`), so nothing to edit; but a PWA is bound to its origin: installs made from `app.` must be reinstalled from `labs.`. |
| Google/Microsoft OAuth, Stripe/Onvo webhooks, Excel/Sheets add-ins | Re-register callback and webhook URLs with `labs.` (the 308 covers browsers and most HTTP clients, but webhook senders often do not follow redirects, so do not rely on it for them). |

**Artifact storage.** Local by default: `PYCARET_STORAGE_BACKEND=local` with
`PYCARET_ARTIFACT_DIR=/data/artifacts` on the `artifacts` volume shared by api
and worker. `Dockerfile.api` pre-creates that directory owned by uid 10001, so
the volume starts with the right owner. No object store is bundled because
`minio/minio` and `minio/mc` are no longer pullable from Docker Hub. For S3 or
an S3-compatible endpoint (AWS, R2, B2, your own MinIO) add
`-f infra/docker/docker-compose.s3.yml`; it only needs env.

**Configuration.** Compose reads `.env` from the compose file's own
directory, i.e. `infra/docker/.env`, **not** the repo root. The names in it
are host-side substitution variables and are not always the application
setting they become — `PYCARET_S3_ACCESS_KEY` is mapped to both
`MINIO_ROOT_USER` (for MinIO) and `PYCARET_STORAGE_ACCESS_KEY` (for the API)
so the two cannot drift. Three have no default and Compose refuses to render
the file without them:

| Variable | Why |
|---|---|
| `PYCARET_PG_PASSWORD` | Postgres superuser password and half the `DATABASE_URL` |
| `PYCARET_JWT_SECRET` | Token signing key; the dev default is rejected under `PYCARET_ENVIRONMENT=prod` |
| `PYCARET_SECRETS_KEY` | Fernet key for credentials at rest; **not** auto-generated in prod |

Optional, with defaults: `PYCARET_SITE_DOMAIN`, `PYCARET_APP_DOMAIN` (falls back to `PYCARET_DOMAIN`, then `localhost`),
`PYCARET_ACME_EMAIL`, `PYCARET_PG_USER`/`PYCARET_PG_DB` (`pycaret`),
`PYCARET_VERSION` (`local`, the
image tag). Full commentary, including the generation command for each
secret, is in `infra/docker/.env.example`.

**TLS.** `caddy` terminates TLS and proxies the site host to `site` and the app
host to `web`. The domains drive issuance: a public hostname takes the Let's Encrypt path (ports 80 and 443
must be reachable and DNS must already resolve), `localhost` uses Caddy's
internal CA. Certificates persist in the `caddy-data` volume — keep it, or
every `up` re-issues and burns the Let's Encrypt rate limit.

> **Verified how far.** The stack was run end to end on 2026-08-10 with
> `PYCARET_DOMAIN=localhost` and Caddy's internal CA: migrations at head,
> a run executed by the standalone `worker` through Redis, the artifact in
> the then-bundled MinIO, the download streaming back byte-identical. **Let's Encrypt
> issuance has never been exercised** — the public-domain path is verified
> by configuration review only. Full log:
> `docs/superpowers/plans/2026-08-10-prod-compose-smoke-results.md`.

**The API image needs its extras.** `Dockerfile.api` installs
`--extra prod` (`pycaret-server[postgres,s3,redis]`). Without it the image
has neither `psycopg`, `boto3` nor `redis` and cannot run any of the four
backends this stack selects.

## Shared host

To run behind a reverse proxy that already owns 80/443, leave the bundled
Caddy out and join the proxy's external Docker network with
`docker-compose.shared-host.yml`:

```bash
docker compose -f infra/docker/docker-compose.prod.yml \
               -f infra/docker/docker-compose.shared-host.yml \
               up --build -d postgres redis migrate api worker web site
```

`PYCARET_PROXY_NETWORK` (default `proxy`) names that network; it must already
exist. The proxy targets `pycaret-site:8080` (apex) and `pycaret-web:8080`
(app). `web` and `site` still publish no ports. Adjust
`PYCARET_FORWARDED_FOR_HOPS` (default `2`: caddy + web nginx) to the number of
proxies in front of the API in your chain, since the rate limiter trusts it.

## Helm

`infra/helm/pycaret/` is a real chart — `Chart.yaml`, `values.yaml` and five
templates (`api-deployment`, `web-deployment`, `worker-deployment`,
`site-deployment` (opt-in, `site.enabled`), `dependencies`, `ingress`, plus
`_helpers.tpl`). Artifacts use S3 (`externalS3`); the bundled MinIO is off by
default. It is **not a stub**, but it
has never been installed against a cluster, linted in CI, or verified in any
way. Treat it as a starting point, not a supported deployment path.

## Terraform

`infra/terraform/{aws,gcp,azure}/` are V2 stubs.
