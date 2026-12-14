# Production Compose stack — TLS, packaging, and the never-run backends

*2026-08-09 · branch `feat/prod-compose-tls`*

## Problem

`infra/docker/docker-compose.prod.yml` selects three backends — Postgres,
Redis, MinIO — that the production image cannot run. The file has never
been executed. Its own header says "Nothing here is production-grade
as-is"; that turned out to be literal.

Four independent defects, found by reading the compose file against the
code it drives:

1. **`redis` is declared nowhere.** `runs/queue_redis.py` late-imports
   `redis` and its docstring points at `pip install pycaret-server[redis]`
   — but no `redis` extra exists. The full extra list is `postgres`,
   `mysql`, `sqlserver`, `oracle`, `bigquery`, `snowflake`, `excel`,
   `parquet`, `s3`, `connectors`, `export`, `notebook`, `llm-anthropic`,
   `llm-openai`, `llm`, `dev`, `test`. Setting `PYCARET_RUNS_BACKEND=redis`
   raises `ModuleNotFoundError` on the first enqueue. Same class as the
   `cloudpickle` packaging bug fixed earlier the same day.

2. **`Dockerfile.api` installs no extras.** Line 38 is
   `uv sync --package pycaret-server --no-dev --frozen`, so `psycopg`
   (the `postgres` extra) and `boto3` (the `s3` extra) are absent from the
   image — while the prod compose sets `postgresql+psycopg://` and
   `PYCARET_STORAGE_BACKEND=minio`.

3. **Presigned URLs escape the Docker network.** `api/runs.py:596-601`
   returns `RedirectResponse(store.presigned_url(...))` to the browser.
   With `PYCARET_STORAGE_ENDPOINT_URL=http://minio:9000` the 302 points at
   a hostname that only resolves inside the compose network, so
   downloading a trial's fitted pipeline fails.

4. **No TLS and no reverse proxy.** `api` and `web` each publish a host
   port; the browser sees two origins over plain HTTP.

Plus four smaller defects in the same file:

- **The Fernet key is silently unstable.** `docker-entrypoint.sh`
  persists `PYCARET_SECRETS_KEY` to `/data/.secrets/fernet.key`, but the
  prod compose mounts no volume at `/data`. `Dockerfile.api`'s
  `VOLUME ["/data"]` means `api` and `worker` each get their *own*
  anonymous volume, so they generate *different* keys — and both are lost
  on `docker compose down -v`. Every encrypted secret in the DB becomes
  unreadable. This is the session-55 bug the entrypoint comment warns
  against.
- **Nothing runs migrations.** The entrypoint only handles the key, then
  `exec`s. Postgres starts empty.
- **No fail-fast on weak secrets.** `config.py` has no validator;
  `PYCARET_ENVIRONMENT=prod` with `jwt_secret="prod-please-override"`
  boots without complaint.
- **No healthchecks** on `api` / `worker` / `web` (the root `compose.yml`
  has them; the prod file dropped them), and `worker` waits on
  `service_started` rather than `service_healthy`.

## Goal

One command brings up a stack a self-hoster can put on a server with a
domain, reachable over HTTPS, with the Redis/worker and MinIO paths
actually exercised end to end for the first time.

Out of scope: Helm, Terraform, resource limits, replicas, multi-host.

## Design

### Topology

Caddy becomes the only service that publishes ports. Everything else stays
on the internal network.

```
internet ──443/80──> caddy ──> web:8080 (nginx, unchanged)
                                 ├── /api/          ──> api:8020
                                 ├── /api/v1/runs/  ──> api:8020  (WebSocket)
                                 └── /*             ──> Vite bundle

           api ──> postgres:5432 · redis:6379 · minio:9000
        worker ──> postgres:5432 · redis:6379 · minio:9000
```

`nginx.ui.conf` already routes `/api/`, `/api/v1/runs/` with WebSocket
upgrade, `/healthz`, and an SPA fallback. Caddy therefore terminates TLS
and forwards everything to `web:8080` — the same UI image serves dev and
prod, and no routing logic is duplicated.

`infra/docker/Caddyfile`:

```
{$PYCARET_DOMAIN} {
    encode zstd gzip
    reverse_proxy web:8080
}
```

Certificates persist in a `caddy-data` volume. Without it Caddy re-issues
on every `up` and hits Let's Encrypt rate limits. With
`PYCARET_DOMAIN=localhost` Caddy issues from its internal CA, which is how
the stack gets verified locally.

### Packaging

Two new extras in `services/api/pyproject.toml`:

```toml
redis = ["redis>=5.0"]
prod  = ["pycaret-server[postgres,s3,redis]"]
```

`redis` matches the install command `queue_redis.py` already documents.
`prod` is the bundle a deployment installs, mirroring the existing
`connectors` and `llm` bundling pattern.

`Dockerfile.api`'s deps stage gains `--extra prod`. The image is *the*
deployment image; `psycopg[binary]`, `boto3`, and `redis` are modest.

This adds `redis` as a new top-level dependency, so it needs an ADR in
`docs/revamp/DECISIONS.md` (required by AGENTS.md's dependency-discipline
rule).

### Presigned URLs

New setting `storage_public_endpoint_url`, used *only* when signing.

The rule keys off whether a **custom endpoint** is in play, not off the
backend name — `factory.py` resolves `s3` and `minio` through the same
branch, so `S3ObjectStore` never learns which name the operator wrote:

| `public_endpoint_url` | `endpoint_url` | `presigned_url()` |
|---|---|---|
| set | anything | presign against the public endpoint |
| unset | unset (real AWS S3) | presign against AWS — unchanged |
| unset | set (MinIO, or any custom endpoint) | `None` |

`None` makes `api/runs.py` fall through to streaming the object through
the API. That is the case that matters: a default MinIO deploy becomes
correct out of the box instead of emitting dead redirects. Streaming costs
a hop; presigning stays available to anyone who exposes their object store
publicly and sets the new variable.

A custom endpoint that *is* publicly reachable is treated as unreachable
until the operator says otherwise. That is the safe direction to be wrong
in — a slow download beats a broken one — and one variable opts back in.

`S3ObjectStore` takes the new value; `storage/factory.py` passes it
through.

### Secrets

In prod, `PYCARET_SECRETS_KEY` becomes **required**, enforced by a
`model_validator` on `Settings` that fires only when
`environment == "prod"`. It also rejects the default `jwt_secret`.

The alternative — a shared `/data` volume so the entrypoint's generated
key is reused — was rejected: `api` and `worker` start concurrently and
would race to create the file, and a key that exists only inside a Docker
volume is absent from every backup and dies with `down -v`. The root
`compose.yml` keeps auto-generation, which is where zero-touch matters.

This is the only change outside `infra/` and packaging that touches
runtime behavior.

### Migrations

A one-shot `migrate` service runs `pycaret-server migrate` (the subcommand
exists, `cli.py:216`). `api` and `worker` gain
`depends_on: migrate: {condition: service_completed_successfully}`.

### Hardening

- Healthchecks on `api`, `worker`, `web`, `caddy`; `worker` waits for
  `api` to be `service_healthy`.
- Only `caddy` publishes ports (80, 443). MinIO's console stays internal,
  reachable over an SSH tunnel — documented, not exposed.
- `PYCARET_CORS_ORIGINS` becomes `["https://${PYCARET_DOMAIN}"]`.
- Images tagged `pycaret-api:${PYCARET_VERSION:-local}` instead of `:dev`.
- `json-file` log rotation (`max-size`, `max-file`) on every service.

## Files

| File | Change |
|---|---|
| `infra/docker/docker-compose.prod.yml` | rewrite |
| `infra/docker/Caddyfile` | new |
| `infra/docker/Dockerfile.api` | `--extra prod` |
| `infra/README.md` | stale: points at a `docker-compose.yml` that does not exist; calls Helm a stub though the chart has five templates |
| `.env.example` | prod variables |
| `services/api/pyproject.toml` | `redis` + `prod` extras |
| `services/api/pycaret_server/config.py` | prod validator + `storage_public_endpoint_url` |
| `services/api/pycaret_server/storage/{s3,factory}.py` | public endpoint for signing |
| `services/api/tests/test_config_prod.py` | new |
| `services/api/tests/test_storage.py` | extend |
| `uv.lock` | regenerate |
| `docs/revamp/{DECISIONS,STATUS,release_notes_pycaret4}.md` | ADR + session log |

## Testing

**Unit** — the prod validator (rejects default `jwt_secret`, rejects
missing `secrets_key`, accepts a well-formed prod config, stays silent in
dev) and the three rows of the presigning matrix above.

**Static** — `docker compose -f infra/docker/docker-compose.prod.yml config`.

**End to end**, with `PYCARET_DOMAIN=localhost`:

1. All services report `healthy`.
2. HTTPS serves the UI; `/healthz` returns 200 *through Caddy*.
3. Postgres has a populated `alembic_version` table.
4. A run executes through the Redis queue and the worker — not the
   in-process executor.
5. The resulting artifact lands in the MinIO bucket.
6. Downloading the trial pipeline returns the file rather than a dead 302.

Steps 4-6 are the ones that have never run. They are the point of the
exercise.

## Risks

- **Steps 4-6 may surface bugs in `queue_redis.py`, `worker.py`, or
  `storage/s3.py`.** Those modules are implemented but unexercised. Fixing
  what they surface is unbudgeted; it gets reported before being taken on.
- **Let's Encrypt is never exercised.** Local verification uses Caddy's
  internal CA. The public-domain path is verified by configuration review
  only, since no public DNS points here.
- **`docs/revamp/` is on CLAUDE.md's must-not-modify list**, while
  AGENTS.md's workflow requires updating `STATUS.md`, `DECISIONS.md`, and
  the release notes — and recent commits (`a593997c`, `9970eee8`) do
  exactly that. Proceeding on the established practice; flagged because
  the two files disagree.
- `origin` is the real upstream `github.com/pycaret/pycaret`. This branch
  stays local; nothing is pushed.
