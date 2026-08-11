# Prod Compose stack — end-to-end smoke test results

**Date:** 2026-08-10
**Branch:** `feat/prod-compose-tls` (HEAD `8b9dedbe`)
**Stack:** `infra/docker/docker-compose.prod.yml`, `PYCARET_DOMAIN=localhost`
**Host:** Docker 28.5.1, 8 GB total memory (7.598 GiB visible to containers)

## Outcome

**BLOCKED at Step 1.** The one-shot `migrate` service exits 1 against
PostgreSQL, so no schema is created. `api` gates on
`migrate: service_completed_successfully`, and `worker`, `web` and `caddy`
gate transitively on `api`. Steps 3–7 could not be executed as written.

The failure is **not** in anything Tasks 1–5 changed. It is a
dialect-portability defect in three Alembic migrations that have only ever
been run against SQLite. This is the first time this repo's migration chain
has been applied to PostgreSQL.

| Step | What it checks | Result |
|---|---|---|
| 1 | `up --build` | **FAIL** — `migrate` exits 1 |
| 2 | all services healthy / exited-0 | **FAIL** — 3 of 7 healthy; `migrate` Exited(1); `api`/`worker`/`web`/`caddy` never started |
| 3 | HTTPS + `/healthz` through Caddy | **FAIL** — connection refused (Caddy not started). See "Out-of-band diagnostics" — TLS itself is sound. |
| 4 | `alembic_version` has one row | **FAIL** — table does not exist; database is completely empty |
| 5a | bootstrap + token | **NOT RUN** — blocked by Step 4 |
| 5b | RunConfig payload from live OpenAPI | **NOT RUN** — blocked by Step 4 |
| 5c | run went through Redis to the worker | **NOT RUN** — blocked by Step 4 |
| 6 | artifact in MinIO | **NOT RUN** as written — see partial evidence below |
| 7 | trial download streams (Task 3's fix) | **NOT RUN** — blocked by Step 4 |

---

## Step 1 — Bring the stack up

```bash
docker compose -f infra/docker/docker-compose.prod.yml up --build -d
```

Both images built successfully (`pycaret-api:local` 856 MB,
`pycaret-web:local` 141 MB). The Vite build took roughly 20 minutes on this
host and was **not** OOM-killed. Compose then aborted:

```
 pycaret-api:local  Built
 pycaret-web:local  Built
 Container pycaret-prod-minio-1  Healthy
 Container pycaret-prod-postgres-1  Healthy
 Container pycaret-prod-redis-1  Healthy
 Container pycaret-prod-minio-bootstrap-1  Exited
 Container pycaret-prod-migrate-1  service "migrate" didn't complete successfully: exit 1
service "migrate" didn't complete successfully: exit 1
```

**FAIL.**

---

## Step 2 — Wait for health and record it

```bash
docker compose -f infra/docker/docker-compose.prod.yml ps
```

Actual (immediately after Step 1 aborted):

```
NAME                      IMAGE                COMMAND                  SERVICE    STATUS
pycaret-prod-minio-1      minio/minio:latest   "/usr/bin/docker-ent…"   minio      Up 29 seconds (healthy)
pycaret-prod-postgres-1   postgres:16-alpine   "docker-entrypoint.s…"   postgres   Up 29 seconds (healthy)
pycaret-prod-redis-1      redis:7-alpine       "docker-entrypoint.s…"   redis      Up 29 seconds (healthy)
```

`docker compose ps -a` (includes stopped/created):

```
pycaret-prod-api-1               pycaret-api:local    api               Created
pycaret-prod-caddy-1             caddy:2-alpine       caddy             Created
pycaret-prod-migrate-1           pycaret-api:local    migrate           Exited (1)
pycaret-prod-minio-1             minio/minio:latest   minio             Up 2 minutes (healthy)
pycaret-prod-minio-bootstrap-1   minio/mc:latest      minio-bootstrap   Exited (0)
pycaret-prod-postgres-1          postgres:16-alpine   postgres          Up 2 minutes (healthy)
pycaret-prod-redis-1             redis:7-alpine       redis             Up 2 minutes (healthy)
pycaret-prod-web-1               pycaret-web:local    web               Created
pycaret-prod-worker-1            pycaret-api:local    worker            Created
```

Expected: all seven healthy/running, `migrate` and `minio-bootstrap`
exited 0. Actual: 3 of 7 healthy, `minio-bootstrap` exited 0 (pass),
`migrate` **exited 1**, and four services never left `Created`.

OOM was ruled out explicitly:

```bash
docker inspect pycaret-prod-migrate-1 --format '{{.State.OOMKilled}}'
# false   (ExitCode=1)
```

**FAIL.**

---

## Step 3 — Verify HTTPS and /healthz through Caddy

```bash
curl -sk -o /dev/null -w '%{http_code} %{scheme}\n' https://localhost/healthz
```

Actual:

```
000 https
exit=7          # curl: (7) Failed to connect
```

Caddy was still in `Created` state because its dependency chain
(`caddy` → `web` → `api` → `migrate`) never completed. **FAIL** — but see
the out-of-band diagnostic below: this is a downstream consequence, not a
TLS defect.

---

## Step 4 — Verify migrations actually ran

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T postgres \
  psql -U pycaret -d pycaret -c "select version_num from alembic_version;"
```

Actual:

```
ERROR:  relation "alembic_version" does not exist
LINE 1: select version_num from alembic_version;
                                ^
```

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T postgres \
  psql -U pycaret -d pycaret -c "\dt"
# Did not find any relations.
```

The database is entirely empty. PostgreSQL DDL is transactional, so the
whole `alembic upgrade head` rolled back — including every revision that
had already succeeded before the failing one. **FAIL.**

### Root cause

`docker compose logs migrate`, tail:

```
sqlalchemy.exc.ProgrammingError: (psycopg.errors.DatatypeMismatch)
column "enabled" is of type boolean but default expression is of type integer
HINT:  You will need to rewrite or cast the expression.
[SQL:
CREATE TABLE git_repositories (
	id VARCHAR(36) NOT NULL,
	workspace_id VARCHAR(36) NOT NULL,
	project_id VARCHAR(36),
	provider VARCHAR(32) NOT NULL,
	url VARCHAR(512) NOT NULL,
	default_branch VARCHAR(128) DEFAULT 'main' NOT NULL,
	path_prefix VARCHAR(256),
	secret_id VARCHAR(36),
	enabled BOOLEAN DEFAULT 1 NOT NULL,
	...
)
]
```

Call site (`db/bootstrap.py:238` → `alembic command.upgrade`) — a plain
`alembic upgrade head`, nothing environment-specific.

The offending pattern is `sa.Boolean()` with an **integer** `server_default`.
SQLite accepts `DEFAULT 1` on a `BOOLEAN` column (it has no real boolean
type); PostgreSQL rejects it. Three occurrences are on the **upgrade** path
and will each fail in turn:

| File | Line | Column | Default |
|---|---|---|---|
| `services/api/pycaret_server/migrations/versions/20260514_1000_b2c3d4e5f6a8_session30_phases_4_5_7_10_12.py` | 189 | `git_repositories.enabled` | `sa.text("1")` |
| `services/api/pycaret_server/migrations/versions/20260514_1000_b2c3d4e5f6a8_session30_phases_4_5_7_10_12.py` | 370 | `alert_rules.enabled` | `sa.text("1")` |
| `services/api/pycaret_server/migrations/versions/20260516_1200_d4e5f6a8b9c0_session32_revert_trial_run.py` | 78 | `trials.is_best` | `sa.text("0")` |

Two further occurrences (`20260512_2000_f0a1b2c3d4e5…:194` and the
`downgrade()` half of `20260516_1200_d4e5f6a8b9c0…`) sit inside
`downgrade()` and only bite on a rollback.

Only the first one has actually been observed to fail, because Alembic
aborts on it; the other two are the same construct and are named here so a
fix is not attempted one round-trip at a time. The idiomatic fix is
`sa.true()` / `sa.false()`, which the repo already uses elsewhere (e.g.
`20260517_1300_e5f6a8b9c0d1…:42`).

**No fix was applied — this task is a verification gate.**

---

## Steps 5a / 5b / 5c — NOT RUN

`api` cannot start without a schema, so there is no HTTP surface to
bootstrap against, no live OpenAPI to read the `RunConfig` shape from, and
no run to dispatch. Confirmed directly by forcing `api` up out of
dependency order:

```bash
docker compose -f infra/docker/docker-compose.prod.yml up -d --no-deps api
```

```
RuntimeError: Database is empty and dev_auto_migrate=False.
Run `pycaret-server migrate` or `alembic upgrade head` before starting the server.
ERROR:    Application startup failed. Exiting.
```

(`app.py:80` → `db/bootstrap.py:81`. `dev_auto_migrate` is only true for
SQLite URLs, so the prod path is correctly strict — this is the guard doing
its job, not a second bug.) Because `restart: unless-stopped` is set, `api`
crash-loops for as long as the stack is up.

**The Redis-queue → worker path (Step 5c) remains completely unexercised.**
That was the single most valuable assertion in this task and it is still
outstanding.

---

## Step 6 — Verify the artifact landed in MinIO

Not runnable as written (no run was ever produced). Two related findings
were recorded anyway, because the MinIO layer *was* reachable:

**6a. The brief's command fails on its own terms.**

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T minio \
  mc ls --recursive local/pycaret-artifacts
# mc: <ERROR> Unable to list folder. Access Denied.
```

The `local` alias baked into the `minio/minio` image is unauthenticated. It
is sufficient for the container's `mc ready local` healthcheck but not for
`mc ls`. A working invocation needs credentials:

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T minio sh -c \
  'mc alias set smoke http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null \
   && mc ls --recursive smoke/pycaret-artifacts'
```

**6b. MinIO storage itself is wired correctly.** `minio-bootstrap` exited 0
and created the bucket:

```
minio-bootstrap-1  | Added `local` successfully.
minio-bootstrap-1  | Bucket created successfully `local/pycaret-artifacts`.
minio-bootstrap-1  | bucket ready
```

A direct round-trip through the API image's object-store layer
(`docker compose run --rm --no-deps api python -c ...`) succeeded:

```
scheme= s3 class= S3ObjectStore
put -> s3://pycaret-artifacts/smoke/probe.bin
presigned -> None
read back -> b'hello-smoke'
```

and the object was visible via the authenticated `mc ls`
(`11B STANDARD smoke/probe.bin`; removed afterwards).

This confirms the `prod` extra (`boto3`) is present in the image, that
`PYCARET_STORAGE_BACKEND=minio` resolves through the factory to
`S3ObjectStore`, and that read/write against `http://minio:9000` works.

---

## Step 7 — Verify the trial download streams instead of dead-redirecting

**NOT RUN** — requires a completed run and a trial artifact.

Partial supporting evidence only: the probe above shows
`presigned_url(...) -> None` for this exact configuration
(`PYCARET_STORAGE_ENDPOINT_URL=http://minio:9000` with no
`PYCARET_STORAGE_PUBLIC_ENDPOINT_URL`). That is the precondition
`resolve_signing_endpoint` uses to route `download_trial` down the
streaming branch rather than emitting a 302 to `minio:9000`. So Task 3's
gate resolves the intended way — but the HTTP endpoint itself, and the
`StreamingResponse` path in `api/runs.py:595`, were **never executed**.
Task 3's fix is still unverified under real conditions.

---

## Out-of-band diagnostics (not part of the brief)

These were run to separate "broken" from "untested". No code was changed.

**TLS through Caddy is sound.** Starting `web` + `caddy` with `--no-deps`
(bypassing the dead `api`):

```bash
docker compose -f infra/docker/docker-compose.prod.yml up -d --no-deps web caddy
curl -sk -o /dev/null -w '%{http_code} %{scheme} tls=%{ssl_verify_result}\n' https://localhost/
# 200 https tls=0
curl -sk -o /dev/null -w '%{http_code} %{scheme}\n' https://localhost/healthz
# 502 https
```

Caddy terminated TLS on `localhost` with its internal CA and served the
SPA through nginx. `/healthz` returns 502 purely because `api` is down.
Task 5's Caddy work is therefore not implicated in the Step 3 failure, and
the `caddy` healthcheck's `--resolve` form behaves as documented.

**`pycaret-server doctor` reports a misleading storage line.**

```bash
docker compose -f infra/docker/docker-compose.prod.yml run --rm --no-deps -T api pycaret-server doctor
```

```
database  OK   url=postgresql+psycopg://pycaret:<redacted>@postgres:5432/pycaret
redis     OK   url=redis://redis:6379/0
storage   OK   dir=/data/artifacts
```

DB and Redis reachability are genuine and useful. The storage line is not:
`cli.py:_doctor` unconditionally probes `settings.artifact_dir` on the local
filesystem and never consults `settings.storage_backend`. On a
MinIO-backed deployment it prints `OK` for a directory the object store
does not use, and would keep printing `OK` with MinIO completely
unreachable. Minor, but it makes `doctor` untrustworthy as the "three
backends are wired" check in exactly the deployment it matters for.

**Cosmetic:** every `pycaret-server` invocation in the container emits
`PermissionError: [Errno 13] Permission denied: '/app/logs.log'` from
`packages/engine/pycaret/internal/logging.py:150` — the engine tries to
attach a `FileHandler` in a working directory the non-root container user
cannot write. It degrades to a warning and does not affect behaviour, but
it puts a traceback in front of every CLI run in prod.

---

## What this run did and did not establish

Established:

- Both images build from a clean tree; the Vite build completes on an 8 GB
  host without being OOM-killed.
- `postgres`, `redis`, `minio` come up healthy; `minio-bootstrap` creates
  the bucket and exits 0.
- MinIO is reachable from the API image, `S3ObjectStore` round-trips
  bytes, and presigning is correctly refused for the internal endpoint.
- Caddy issues an internal-CA cert for `localhost` and proxies to nginx
  over TLS.
- The API's "database is empty" guard correctly refuses to start.

Not established — still entirely unexercised:

- Alembic's migration chain against PostgreSQL.
- The Redis job queue.
- The standalone `worker` process claiming and executing a Job.
- Artifact write from a real run.
- `GET /runs/{id}/trials/{id}/download` streaming (Task 3's acceptance test).

## Teardown

```bash
docker compose -f infra/docker/docker-compose.prod.yml down
```

Volumes were retained (`down`, not `down -v`). The Postgres volume holds an
empty database with no `alembic_version` row, so a re-run after the
migration fix will retry `alembic upgrade head` from scratch without
needing `-v`. The `smoke/probe.bin` test object was removed from the
bucket before teardown.
