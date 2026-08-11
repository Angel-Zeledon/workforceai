# Production Compose Stack Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `infra/docker/docker-compose.prod.yml` a stack that actually boots — Postgres, Redis, MinIO and a worker that the production image can run — behind Caddy with automatic TLS.

**Architecture:** Caddy terminates TLS and forwards everything to `web:8080`, whose nginx already splits `/api/` and the `/api/v1/runs/` WebSocket. Packaging gains a `redis` extra and a `prod` bundle that the API image installs. Presigning becomes conditional on a publicly reachable object-store endpoint, falling back to streaming through the API.

**Tech Stack:** Docker Compose, Caddy 2, Postgres 16, Redis 7, MinIO, uv, pydantic-settings, pytest.

## Global Constraints

- Spec: `docs/superpowers/specs/2026-08-09-prod-compose-tls-design.md`. Branch: `feat/prod-compose-tls`.
- `origin` is the real upstream `github.com/pycaret/pycaret`. **Never push.** Commit locally only.
- Never modify `version = …` in any `pyproject.toml`.
- Python floor 3.11, target 3.13. `from __future__ import annotations` at the top of every module.
- Absolute imports only inside `pycaret_server/`. Lazy-import heavy optional deps inside the function that needs them.
- Type hints on all new Python. numpydoc docstrings, short and truthful, describing *why*.
- `uv run ruff check . && uv run ruff format --check .` must exit 0 — it does today, keep it that way.
- Server tests: `uv run --package pycaret-server pytest services/api/tests/ -q`. Baseline is **297 passed / 1 skipped / 0 failed**. A `failed` is always a real regression.
- **The baseline only holds in a full environment.** `uv sync` *replaces* the environment, so a scoped sync (`--package pycaret-server --extra prod`) uninstalls the other extras and the suite reports ~279 passed / 10 skipped — skips, not failures, because `fd751e04` made a missing extra skip rather than fail. That is not a regression. Before running the suite for a baseline comparison, restore the full env: `uv sync --all-packages --all-extras` (the CI target, per `docs/for_developers/TESTING.md`). Leave the environment in that state when you finish. *(Discovered during Task 1 — the trap is silent, since the numbers merely shift between passed and skipped.)*
- Out of scope: Helm, Terraform, resource limits, replicas, multi-host.

---

### Task 1: `redis` and `prod` extras

The `redis` extra is what `queue_redis.py`'s docstring already tells users to install. It does not exist, so `PYCARET_RUNS_BACKEND=redis` raises `ModuleNotFoundError` on the first enqueue.

**Files:**
- Modify: `services/api/pyproject.toml:75-85`
- Modify: `uv.lock` (regenerated)

**Interfaces:**
- Produces: extras `redis` and `prod`, installable as `pycaret-server[prod]`. Task 4 installs `prod` in the image.

- [ ] **Step 1: Add the two extras**

In `services/api/pyproject.toml`, directly after the `s3 = [...]` line:

```toml
# Redis-backed job queue (PYCARET_RUNS_BACKEND=redis) + the worker process.
# Late-imported by runs/queue_redis.py so the SQLite + in-process dev path
# doesn't pull it in.
redis = ["redis>=5.0"]
```

Then, after the `connectors = [...]` block:

```toml
# The deployment bundle: what infra/docker/docker-compose.prod.yml needs to
# boot. Postgres for the DB, s3 for MinIO artifact storage, redis for the
# job queue. Mirrors the `connectors` / `llm` self-referential bundling.
prod = ["pycaret-server[postgres,s3,redis]"]
```

- [ ] **Step 2: Verify the extra resolves and installs**

Run: `uv sync --package pycaret-server --extra prod`
Expected: succeeds and rewrites `uv.lock`.

- [ ] **Step 3: Verify the three modules import**

Run:
```bash
uv run --package pycaret-server python -c "import redis, boto3, psycopg; print('ok')"
```
Expected: `ok`

- [ ] **Step 4: Verify the queue adapter reports healthy-false rather than crashing**

`is_healthy` should now return `False` (nothing listening) instead of raising `ModuleNotFoundError`.

Run:
```bash
uv run --package pycaret-server python -c "from pycaret_server.runs.queue_redis import is_healthy; print(is_healthy('redis://127.0.0.1:6379/0'))"
```
Expected: `False`

- [ ] **Step 5: Confirm the suite still passes**

Run: `uv run --package pycaret-server pytest services/api/tests/ -q`
Expected: 297 passed / 1 skipped / 0 failed.

- [ ] **Step 6: Commit**

```bash
git add services/api/pyproject.toml uv.lock
git commit -m "fix(packaging): declare the redis dependency and add a prod bundle

queue_redis.py late-imports redis and its docstring points at
\`pip install pycaret-server[redis]\`, but no such extra existed in any
pyproject in the workspace — PYCARET_RUNS_BACKEND=redis raised
ModuleNotFoundError on the first enqueue. Same class as the cloudpickle
bug fixed in fix/backend-test-baseline.

\`prod\` bundles postgres + s3 + redis: exactly what the production
compose stack selects."
```

---

### Task 2: fail-fast on weak prod secrets

`PYCARET_ENVIRONMENT=prod` currently boots with the shipped dev `jwt_secret` and no `secrets_key`, which silently makes every encrypted value non-durable.

**Files:**
- Modify: `services/api/pycaret_server/config.py`
- Create: `services/api/tests/test_config_prod.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `Settings` raises `pydantic.ValidationError` when `environment == "prod"` and either `jwt_secret` is the shipped default or `secrets_key` is unset. Task 5's compose file must therefore supply both.

- [ ] **Step 1: Write the failing tests**

Create `services/api/tests/test_config_prod.py`:

```python
"""Production configuration guards.

The dev defaults are deliberately weak. These tests pin the boundary
where that stops being acceptable, so a prod deploy fails at startup
instead of silently running on a public-knowledge JWT secret or losing
every encrypted secret on restart.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from pycaret_server.config import Settings

_GOOD_KEY = "sJ8kK4h1mVxQ0pR2tY6uZ9wC3eF5gH7jL0nP8sT4vX0="


def test_prod_rejects_the_default_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="PYCARET_JWT_SECRET"):
        Settings(environment="prod", secrets_key=_GOOD_KEY)


def test_prod_rejects_a_missing_secrets_key() -> None:
    with pytest.raises(ValidationError, match="PYCARET_SECRETS_KEY"):
        Settings(environment="prod", jwt_secret="a-real-secret")


def test_prod_accepts_a_well_formed_config() -> None:
    s = Settings(environment="prod", jwt_secret="a-real-secret", secrets_key=_GOOD_KEY)
    assert s.environment == "prod"


def test_dev_stays_permissive() -> None:
    """The whole point of the dev defaults is that `pycaret-server serve` just runs."""
    s = Settings()
    assert s.environment == "dev"
    assert s.secrets_key is None


def test_staging_is_not_prod() -> None:
    """Only `prod` is guarded; staging keeps the dev ergonomics."""
    assert Settings(environment="staging").environment == "staging"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run --package pycaret-server pytest services/api/tests/test_config_prod.py -q`
Expected: 3 failures — `test_prod_rejects_the_default_jwt_secret`, `test_prod_rejects_a_missing_secrets_key` (no `ValidationError` raised); the other three pass.

- [ ] **Step 3: Implement the validator**

In `services/api/pycaret_server/config.py`, change the import on line 8 to:

```python
from pydantic import Field, model_validator
```

Add this constant just above `class Settings(BaseSettings):`:

```python
# The shipped dev JWT secret. Public knowledge — anyone can mint a token
# with it, so prod must not boot on it.
_DEV_JWT_SECRET = "dev-only-jwt-secret-do-not-use-in-prod"
```

Change line 40 to reference it:

```python
    jwt_secret: str = _DEV_JWT_SECRET
```

Then add this method as the last member of the `Settings` class:

```python
    @model_validator(mode="after")
    def _guard_production(self) -> Settings:
        """Refuse to boot a prod deploy on dev-grade secrets.

        Both failures are silent in production otherwise: the default JWT
        secret is in the published source, and an unset Fernet key makes
        the server mint an ephemeral one per process — so every encrypted
        credential in the DB becomes unreadable on the next restart, and
        two processes sharing a database disagree about what they can read.
        """
        if self.environment != "prod":
            return self
        problems: list[str] = []
        if self.jwt_secret == _DEV_JWT_SECRET:
            problems.append(
                "PYCARET_JWT_SECRET is still the shipped dev default; generate one with "
                '`python -c "import secrets; print(secrets.token_hex(32))"`'
            )
        if not self.secrets_key:
            problems.append(
                "PYCARET_SECRETS_KEY is unset; generate one with "
                '`python -c "from cryptography.fernet import Fernet; '
                'print(Fernet.generate_key().decode())"`'
            )
        if problems:
            raise ValueError(
                "PYCARET_ENVIRONMENT=prod requires: " + "; ".join(problems)
            )
        return self
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run --package pycaret-server pytest services/api/tests/test_config_prod.py -q`
Expected: 5 passed.

- [ ] **Step 5: Confirm nothing else regressed**

Run: `uv run --package pycaret-server pytest services/api/tests/ -q`
Expected: 302 passed / 1 skipped / 0 failed (297 + 5 new).

If any pre-existing test constructs `Settings(environment="prod")` it will now fail. Fix by passing `jwt_secret=` and `secrets_key=`; do not weaken the validator.

- [ ] **Step 6: Lint and commit**

```bash
uv run ruff check services/api && uv run ruff format --check services/api
git add services/api/pycaret_server/config.py services/api/tests/test_config_prod.py
git commit -m "feat(config): fail fast when prod runs on dev-grade secrets

PYCARET_ENVIRONMENT=prod booted happily with the published default JWT
secret and no Fernet key. The second is the quieter of the two: without
PYCARET_SECRETS_KEY the server mints an ephemeral key per process, so
every encrypted credential becomes unreadable on restart and two
processes sharing a DB disagree about what they can decrypt.

Only \`prod\` is guarded. dev and staging keep their ergonomics."
```

---

### Task 3: presign only against a reachable endpoint

`api/runs.py:596-601` 302s the browser to `store.presigned_url(...)`. Under MinIO that URL is `http://minio:9000/...`, which resolves only inside the compose network.

**Files:**
- Modify: `services/api/pycaret_server/storage/s3.py`
- Modify: `services/api/pycaret_server/storage/factory.py:41-47`
- Modify: `services/api/pycaret_server/config.py`
- Modify: `services/api/tests/test_storage.py`

**Interfaces:**
- Consumes: `Settings` from Task 2.
- Produces:
  - `Settings.storage_public_endpoint_url: str | None`
  - `pycaret_server.storage.s3.resolve_signing_endpoint(*, public_endpoint_url: str | None, endpoint_url: str | None) -> tuple[bool, str | None]` returning `(can_presign, endpoint_to_sign_against)`
  - `S3ObjectStore.__init__` gains keyword-only `public_endpoint_url: str | None = None`

`boto3` is not in the `test` extra, so `S3ObjectStore` cannot be constructed in the suite. The decision therefore lives in a module-level pure function that is tested directly.

- [ ] **Step 1: Write the failing tests**

Append to `services/api/tests/test_storage.py`:

```python
def test_signing_against_real_aws_is_allowed() -> None:
    """No custom endpoint means real AWS S3 — presigned URLs are publicly resolvable."""
    from pycaret_server.storage.s3 import resolve_signing_endpoint

    assert resolve_signing_endpoint(public_endpoint_url=None, endpoint_url=None) == (
        True,
        None,
    )


def test_signing_against_a_custom_endpoint_is_refused() -> None:
    """`http://minio:9000` only resolves inside the compose network."""
    from pycaret_server.storage.s3 import resolve_signing_endpoint

    can_sign, endpoint = resolve_signing_endpoint(
        public_endpoint_url=None, endpoint_url="http://minio:9000"
    )
    assert can_sign is False
    assert endpoint is None


def test_an_explicit_public_endpoint_re_enables_signing() -> None:
    """The operator asserts reachability; we sign against what they gave us."""
    from pycaret_server.storage.s3 import resolve_signing_endpoint

    assert resolve_signing_endpoint(
        public_endpoint_url="https://cdn.example.com",
        endpoint_url="http://minio:9000",
    ) == (True, "https://cdn.example.com")


def test_public_endpoint_wins_even_without_a_custom_endpoint() -> None:
    from pycaret_server.storage.s3 import resolve_signing_endpoint

    assert resolve_signing_endpoint(
        public_endpoint_url="https://cdn.example.com", endpoint_url=None
    ) == (True, "https://cdn.example.com")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run --package pycaret-server pytest services/api/tests/test_storage.py -q`
Expected: 4 failures, `ImportError: cannot import name 'resolve_signing_endpoint'`.

- [ ] **Step 3: Implement the resolver and wire it into the driver**

In `services/api/pycaret_server/storage/s3.py`, add above `class S3ObjectStore`:

```python
def resolve_signing_endpoint(
    *, public_endpoint_url: str | None, endpoint_url: str | None
) -> tuple[bool, str | None]:
    """Decide whether a presigned URL would be reachable by a browser.

    Returns ``(can_presign, endpoint_to_sign_against)``.

    Keys off whether a *custom* endpoint is configured rather than off the
    backend name: ``storage/factory.py`` resolves ``s3`` and ``minio``
    through the same branch, so the driver never learns which one the
    operator wrote.

    A custom endpoint that happens to be public is treated as unreachable
    until ``PYCARET_STORAGE_PUBLIC_ENDPOINT_URL`` says otherwise. That is
    the safe direction to be wrong in — the caller falls back to streaming
    through the API, so a slow download beats a dead redirect.
    """
    if public_endpoint_url:
        return True, public_endpoint_url
    if endpoint_url:
        return False, None
    return True, None
```

Add the parameter to `__init__` (after `endpoint_url`):

```python
        public_endpoint_url: str | None = None,
```

and at the end of `__init__`, after `self._client = boto3.client(...)`:

```python
        self._can_presign, signing_endpoint = resolve_signing_endpoint(
            public_endpoint_url=public_endpoint_url, endpoint_url=endpoint_url
        )
        # Presigned URLs are signed for a specific host (SigV4 covers the
        # Host header), so signing for a public endpoint needs its own
        # client. Reuse the main one when the endpoint is unchanged.
        if self._can_presign and signing_endpoint not in (None, endpoint_url):
            self._signing_client = boto3.client(
                "s3",
                region_name=region,
                endpoint_url=signing_endpoint,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
            )
        else:
            self._signing_client = self._client
```

Replace `presigned_url` with:

```python
    def presigned_url(self, uri: str, *, expires_in: int = 3600) -> str | None:
        """Return a browser-usable URL, or ``None`` to make the caller stream.

        ``None`` is not an error path — ``api/runs.py`` falls back to
        streaming the object through the API, which is correct for an
        object store that is only reachable inside the deploy's network.
        """
        if not self._can_presign:
            return None
        try:
            return self._signing_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket, "Key": self._key_for(uri)},
                ExpiresIn=expires_in,
            )
        except Exception:  # noqa: BLE001
            return None
```

- [ ] **Step 4: Add the setting**

In `services/api/pycaret_server/config.py`, immediately after the `storage_endpoint_url` line:

```python
    # Where a browser can reach the object store, when that differs from
    # the address the server uses. MinIO behind a proxy is the common case:
    # the server talks to `http://minio:9000` over the compose network,
    # which no browser can resolve. Leave unset and the API streams
    # artifacts itself instead of emitting an unreachable redirect.
    storage_public_endpoint_url: str | None = None
```

- [ ] **Step 5: Pass it through the factory**

In `services/api/pycaret_server/storage/factory.py`, add to the `S3ObjectStore(...)` call after `endpoint_url=settings.storage_endpoint_url,`:

```python
                public_endpoint_url=settings.storage_public_endpoint_url,
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `uv run --package pycaret-server pytest services/api/tests/test_storage.py -q`
Expected: all pass, including the 4 new ones.

- [ ] **Step 7: Confirm nothing regressed**

Run: `uv run --package pycaret-server pytest services/api/tests/ -q`
Expected: 306 passed / 1 skipped / 0 failed.

- [ ] **Step 8: Lint and commit**

```bash
uv run ruff check services/api && uv run ruff format --check services/api
git add services/api/pycaret_server/storage/s3.py services/api/pycaret_server/storage/factory.py services/api/pycaret_server/config.py services/api/tests/test_storage.py
git commit -m "fix(storage): don't redirect browsers to an unreachable object store

GET /runs/{id}/trials/{id}/download 302s to presigned_url(). Under
MinIO that is http://minio:9000/..., which resolves only inside the
compose network, so the download just fails.

Presigning is now conditional on a publicly reachable endpoint. Real
AWS S3 is unchanged. A custom endpoint returns None, which makes
api/runs.py stream the object through the API instead — and
PYCARET_STORAGE_PUBLIC_ENDPOINT_URL opts back in."
```

---

### Task 4: build the prod extras into the API image

`Dockerfile.api:38` runs `uv sync --package pycaret-server --no-dev --frozen` — no extras — so `psycopg`, `boto3` and `redis` are absent from the very image the prod compose points at Postgres, MinIO and Redis.

**Files:**
- Modify: `infra/docker/Dockerfile.api:38-42`

**Interfaces:**
- Consumes: the `prod` extra from Task 1.
- Produces: `pycaret-api:local` containing `psycopg`, `boto3`, `redis`.

- [ ] **Step 1: Add the extra to the deps stage**

Replace lines 37-42 of `infra/docker/Dockerfile.api`:

```dockerfile
# Install the runtime deps into a system Python (no venv inside container).
# `--extra prod` pulls psycopg + boto3 + redis: the Postgres, MinIO and
# Redis backends that infra/docker/docker-compose.prod.yml selects. Without
# it the image cannot run the stack it ships with.
RUN uv sync \
    --package pycaret-server \
    --extra prod \
    --no-dev \
    --frozen \
    --no-install-project
```

- [ ] **Step 2: Build the image**

Run:
```bash
docker build -f infra/docker/Dockerfile.api -t pycaret-api:local .
```
Expected: succeeds. The `--frozen` flag requires the `uv.lock` from Task 1; a lock error here means Task 1's regeneration was not committed.

- [ ] **Step 3: Verify the three modules are present in the image**

Run:
```bash
docker run --rm --entrypoint python pycaret-api:local -c "import redis, boto3, psycopg; print('ok')"
```
Expected: `ok`

- [ ] **Step 4: Verify the CLI subcommands the compose file needs**

Run:
```bash
docker run --rm --entrypoint pycaret-server pycaret-api:local --help
```
Expected: usage lists `serve`, `migrate`, `worker`.

- [ ] **Step 5: Commit**

```bash
git add infra/docker/Dockerfile.api
git commit -m "fix(docker): install the prod extras into the API image

The image shipped without psycopg, boto3 or redis while
docker-compose.prod.yml pointed it at Postgres, MinIO and Redis. The
stack could not have booted."
```

---

### Task 5: Caddy and the rewritten prod compose

**Files:**
- Create: `infra/docker/Caddyfile`
- Modify: `infra/docker/docker-compose.prod.yml` (full rewrite)

**Interfaces:**
- Consumes: Tasks 1-4.
- Produces: a stack where only `caddy` publishes ports (80, 443).

- [ ] **Step 1: Write the Caddyfile**

Create `infra/docker/Caddyfile`:

```
# PyCaret Control Plane — TLS terminator.
#
# nginx inside the `web` image already routes /api/, the
# /api/v1/runs/ WebSocket and /healthz to the api service, so Caddy
# forwards everything to one upstream and does not duplicate that
# routing. See infra/docker/nginx.ui.conf.
#
# PYCARET_DOMAIN drives certificate issuance:
#   - a public hostname  → Let's Encrypt (ports 80 + 443 must be reachable)
#   - `localhost`        → Caddy's internal CA, which is how the stack is
#                          verified locally
{
	email {$PYCARET_ACME_EMAIL:admin@example.com}
}

{$PYCARET_DOMAIN:localhost} {
	encode zstd gzip

	# Runs stream events over a long-lived WebSocket; don't cut them off.
	reverse_proxy web:8080 {
		flush_interval -1
	}
}
```

- [ ] **Step 2: Rewrite the compose file**

Replace the entire contents of `infra/docker/docker-compose.prod.yml`:

```yaml
# PyCaret Control Plane — production Compose stack.
#
#   caddy     TLS termination, the only service publishing ports
#   web       React UI behind nginx (also routes /api + /ws to api)
#   api       FastAPI backend
#   worker    picks Jobs off the Redis queue
#   migrate   one-shot `alembic upgrade head`, gates api + worker
#   postgres  production database
#   redis     job queue
#   minio     S3-compatible artifact storage
#
# Run from the repo root:
#   docker compose -f infra/docker/docker-compose.prod.yml up --build
#
# Required in a sibling .env (see .env.example):
#   PYCARET_DOMAIN, PYCARET_ACME_EMAIL, PYCARET_JWT_SECRET,
#   PYCARET_SECRETS_KEY, PYCARET_PG_PASSWORD,
#   PYCARET_S3_ACCESS_KEY, PYCARET_S3_SECRET_KEY
#
# The API refuses to start if PYCARET_JWT_SECRET or PYCARET_SECRETS_KEY is
# missing or left at its dev default — see pycaret_server/config.py.
#
# MinIO's console is deliberately not published. Reach it over an SSH
# tunnel: ssh -L 9001:localhost:9001 <host>, then `docker compose exec`.

name: pycaret-prod

x-logging: &default-logging
  driver: json-file
  options:
    max-size: "10m"
    max-file: "3"

# Every process that touches the DB, the queue or the object store shares
# these. Defined once so api and worker cannot drift apart.
x-backend-env: &backend-env
  PYCARET_DATABASE_URL: postgresql+psycopg://${PYCARET_PG_USER:-pycaret}:${PYCARET_PG_PASSWORD:?set PYCARET_PG_PASSWORD}@postgres:5432/${PYCARET_PG_DB:-pycaret}
  PYCARET_RUNS_BACKEND: redis
  PYCARET_REDIS_URL: redis://redis:6379/0
  PYCARET_STORAGE_BACKEND: minio
  PYCARET_STORAGE_ENDPOINT_URL: http://minio:9000
  PYCARET_STORAGE_BUCKET: ${PYCARET_S3_BUCKET:-pycaret-artifacts}
  PYCARET_STORAGE_ACCESS_KEY: ${PYCARET_S3_ACCESS_KEY:?set PYCARET_S3_ACCESS_KEY}
  PYCARET_STORAGE_SECRET_KEY: ${PYCARET_S3_SECRET_KEY:?set PYCARET_S3_SECRET_KEY}
  PYCARET_JWT_SECRET: ${PYCARET_JWT_SECRET:?set PYCARET_JWT_SECRET}
  PYCARET_SECRETS_KEY: ${PYCARET_SECRETS_KEY:?set PYCARET_SECRETS_KEY}
  PYCARET_ENVIRONMENT: prod

services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: ${PYCARET_PG_USER:-pycaret}
      POSTGRES_PASSWORD: ${PYCARET_PG_PASSWORD:?set PYCARET_PG_PASSWORD}
      POSTGRES_DB: ${PYCARET_PG_DB:-pycaret}
    volumes:
      - postgres-data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${PYCARET_PG_USER:-pycaret}"]
      interval: 10s
      timeout: 3s
      retries: 5
    restart: unless-stopped
    logging: *default-logging

  redis:
    image: redis:7-alpine
    command: ["redis-server", "--save", "60", "1", "--loglevel", "warning"]
    volumes:
      - redis-data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 3s
      retries: 5
    restart: unless-stopped
    logging: *default-logging

  minio:
    image: minio/minio:latest
    command: ["server", "/data", "--console-address", ":9001"]
    environment:
      MINIO_ROOT_USER: ${PYCARET_S3_ACCESS_KEY:?set PYCARET_S3_ACCESS_KEY}
      MINIO_ROOT_PASSWORD: ${PYCARET_S3_SECRET_KEY:?set PYCARET_S3_SECRET_KEY}
    volumes:
      - minio-data:/data
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 10s
      timeout: 3s
      retries: 5
    restart: unless-stopped
    logging: *default-logging

  # One-shot bucket bootstrap so `up` is zero-touch.
  minio-bootstrap:
    image: minio/mc:latest
    depends_on:
      minio:
        condition: service_healthy
    entrypoint: >
      /bin/sh -c "
        mc alias set local http://minio:9000 ${PYCARET_S3_ACCESS_KEY} ${PYCARET_S3_SECRET_KEY} &&
        mc mb --ignore-existing local/${PYCARET_S3_BUCKET:-pycaret-artifacts} &&
        echo 'bucket ready'
      "
    restart: "no"
    logging: *default-logging

  # One-shot schema migration. api and worker wait for this to exit 0 —
  # without it Postgres starts empty and every request 500s.
  migrate:
    build:
      context: ../..
      dockerfile: infra/docker/Dockerfile.api
    image: pycaret-api:${PYCARET_VERSION:-local}
    command: ["pycaret-server", "migrate"]
    depends_on:
      postgres:
        condition: service_healthy
    environment: *backend-env
    restart: "no"
    logging: *default-logging

  api:
    build:
      context: ../..
      dockerfile: infra/docker/Dockerfile.api
    image: pycaret-api:${PYCARET_VERSION:-local}
    depends_on:
      migrate:
        condition: service_completed_successfully
      redis:
        condition: service_healthy
      minio-bootstrap:
        condition: service_completed_successfully
    environment:
      <<: *backend-env
      PYCARET_CORS_ORIGINS: '["https://${PYCARET_DOMAIN:-localhost}"]'
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8020/healthz').status == 200 else 1)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 20s
    restart: unless-stopped
    logging: *default-logging

  worker:
    build:
      context: ../..
      dockerfile: infra/docker/Dockerfile.api
    image: pycaret-api:${PYCARET_VERSION:-local}
    command: ["pycaret-server", "worker", "--queues", "default"]
    depends_on:
      api:
        condition: service_healthy
    environment: *backend-env
    healthcheck:
      test: ["CMD-SHELL", "pgrep -f 'pycaret-server worker' > /dev/null"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 20s
    restart: unless-stopped
    logging: *default-logging

  web:
    build:
      context: ../..
      dockerfile: infra/docker/Dockerfile.ui
    image: pycaret-web:${PYCARET_VERSION:-local}
    depends_on:
      api:
        condition: service_healthy
    healthcheck:
      test: ["CMD-SHELL", "wget -q -O- http://127.0.0.1:8080/ | head -c 50 >/dev/null"]
      interval: 30s
      timeout: 3s
      retries: 3
      start_period: 5s
    restart: unless-stopped
    logging: *default-logging

  caddy:
    image: caddy:2-alpine
    ports:
      - "80:80"
      - "443:443"
    environment:
      PYCARET_DOMAIN: ${PYCARET_DOMAIN:-localhost}
      PYCARET_ACME_EMAIL: ${PYCARET_ACME_EMAIL:-admin@example.com}
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      # Issued certificates. Without this volume Caddy re-issues on every
      # `up` and burns the Let's Encrypt rate limit.
      - caddy-data:/data
      - caddy-config:/config
    depends_on:
      web:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "wget", "-q", "-O-", "--no-check-certificate", "https://127.0.0.1/healthz"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 10s
    restart: unless-stopped
    logging: *default-logging

volumes:
  postgres-data:
  redis-data:
  minio-data:
  caddy-data:
  caddy-config:
```

- [ ] **Step 3: Verify the file refuses to run without secrets**

Run, with no `.env` present:
```bash
docker compose -f infra/docker/docker-compose.prod.yml config >/dev/null
```
Expected: fails, naming `PYCARET_PG_PASSWORD`. This confirms the `:?` guards fire.

- [ ] **Step 4: Create the local verification env file**

Create `infra/docker/.env` (gitignored — confirm with `git check-ignore -v infra/docker/.env`; if it is not ignored, add `infra/docker/.env` to `.gitignore` in this step):

```bash
PYCARET_DOMAIN=localhost
PYCARET_ACME_EMAIL=admin@example.com
PYCARET_PG_PASSWORD=local-verify-pg
PYCARET_S3_ACCESS_KEY=local-verify-minio
PYCARET_S3_SECRET_KEY=local-verify-minio-secret
PYCARET_JWT_SECRET=local-verify-jwt-secret-not-for-real-use
PYCARET_SECRETS_KEY=sJ8kK4h1mVxQ0pR2tY6uZ9wC3eF5gH7jL0nP8sT4vX0=
```

- [ ] **Step 5: Validate the composed config**

Run:
```bash
docker compose -f infra/docker/docker-compose.prod.yml config >/dev/null && echo VALID
```
Expected: `VALID`

- [ ] **Step 6: Commit**

```bash
git add infra/docker/Caddyfile infra/docker/docker-compose.prod.yml
git commit -m "feat(infra): TLS via Caddy and a prod stack that can actually boot

Caddy terminates TLS and is the only service publishing ports; nginx in
the web image keeps routing /api and the runs WebSocket, so the same UI
image serves dev and prod.

Fixes four defects in the old file: no migrations ran, so Postgres
started empty; api and worker each got their own anonymous /data volume
and so generated *different* Fernet keys; api, worker and web had no
healthchecks and worker waited on service_started; and secrets had
permissive defaults. Required secrets now use \`:?\` guards and fail at
\`config\` time rather than at runtime."
```

---

### Task 6: end-to-end verification

Steps 4-6 below exercise the Redis queue, the worker process and MinIO storage together for the first time. This task is a separate gate because it is where unbudgeted bugs surface. **If a step fails, stop and report before fixing** — a failure here is a defect in previously unexercised code, not in this plan's changes.

**Files:**
- Create: `docs/superpowers/plans/2026-08-10-prod-compose-smoke-results.md`

**Interfaces:**
- Consumes: the whole stack from Tasks 1-5.

- [ ] **Step 1: Bring the stack up**

```bash
docker compose -f infra/docker/docker-compose.prod.yml up --build -d
```

- [ ] **Step 2: Wait for health and record it**

```bash
docker compose -f infra/docker/docker-compose.prod.yml ps
```
Expected: `postgres`, `redis`, `minio`, `api`, `worker`, `web`, `caddy` all `healthy` or `running`; `migrate` and `minio-bootstrap` `exited (0)`.

- [ ] **Step 3: Verify HTTPS and /healthz through Caddy**

```bash
curl -sk -o /dev/null -w '%{http_code} %{scheme}\n' https://localhost/healthz
```
Expected: `200 https`

- [ ] **Step 4: Verify migrations actually ran**

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T postgres \
  psql -U pycaret -d pycaret -c "select version_num from alembic_version;"
```
Expected: exactly one row with a revision id.

- [ ] **Step 5a: Bootstrap the instance and capture a token**

`POST /api/v1/setup/bootstrap` creates the admin user and the initial workspace in one call and returns a token pair. It 409s if a user already exists, so this runs exactly once per stack.

```bash
TOKEN=$(curl -sk -X POST https://localhost/api/v1/setup/bootstrap \
  -H 'Content-Type: application/json' \
  -d '{"email":"smoke@example.com","display_name":"Smoke","password":"smoke-verify-pw-1"}' \
  | python -c "import json,sys; print(json.load(sys.stdin)['access_token'])")
echo "${TOKEN:0:12}…"
```
Expected: a non-empty token prefix. A 409 means the stack was already bootstrapped — `down -v` and start over.

- [ ] **Step 5b: Read the exact run payload from the live schema**

The `RunConfig` contract is the single source of truth for this call and is versioned with the server, so read it from the running instance rather than from memory. `docs/revamp/CONTROL_PLANE_SPEC.md § 6` describes the same shape in prose.

```bash
curl -sk https://localhost/api/v1/openapi.json \
  | python -m json.tool > /tmp/openapi.json
python - <<'PY'
import json
spec = json.load(open("/tmp/openapi.json"))
for path, ops in spec["paths"].items():
    if path.rstrip("/").endswith("/runs") and "post" in ops:
        print("POST", path)
        print(json.dumps(ops["post"].get("requestBody", {}), indent=2)[:2000])
PY
```

Record the resolved path and payload in the results file, then create the data source, experiment and run it requires. Use `datasets/index.csv`'s bundled samples rather than uploading a file — the image ships `datasets/` for exactly this.

- [ ] **Step 5c: Verify the worker executed it, not the API**

```bash
docker compose -f infra/docker/docker-compose.prod.yml logs worker | tail -40
```
Expected: worker logs show it claiming and executing the Job. The `api` logs must NOT show in-process execution.

Confirm the queue was really used:
```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T redis \
  redis-cli keys 'pycaret:*'
```
Expected: at least one `pycaret:job:*` key. An empty result means `PYCARET_RUNS_BACKEND=redis` did not take effect and the run went in-process — a real failure, not a flake.

- [ ] **Step 6: Verify the artifact landed in MinIO**

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T minio \
  mc ls --recursive local/pycaret-artifacts
```
Expected: the run's pickled pipeline is listed.

- [ ] **Step 7: Verify the trial download streams instead of dead-redirecting**

```bash
curl -sk -o /tmp/pipeline.pkl -w '%{http_code} %{size_download}\n' \
  -H "Authorization: Bearer $TOKEN" \
  https://localhost/api/v1/runs/$RUN_ID/trials/$TRIAL_ID/download
```
Expected: `200` and a non-zero size — not a 302 to `minio:9000`. This is Task 3's fix under real conditions.

- [ ] **Step 8: Write the results file**

Create `docs/superpowers/plans/2026-08-10-prod-compose-smoke-results.md` recording, for each of steps 2-7: the exact command, the actual output, and PASS/FAIL. Record measured facts, not intentions. If a step failed, state what failed and what it implies — do not paper over it.

- [ ] **Step 9: Tear down and commit**

```bash
docker compose -f infra/docker/docker-compose.prod.yml down
git add docs/superpowers/plans/2026-08-10-prod-compose-smoke-results.md
git commit -m "docs(infra): record the prod stack smoke test

First end-to-end execution of the Redis queue, worker process and MinIO
storage paths. They were implemented across earlier phases and never
run together."
```

---

### Task 7: documentation

**Files:**
- Modify: `infra/README.md`
- Modify: `.env.example`
- Modify: `docs/revamp/DECISIONS.md`
- Modify: `docs/revamp/STATUS.md`
- Modify: `docs/revamp/release_notes_pycaret4.md`

`CLAUDE.md` lists `docs/revamp/` as must-not-modify while `AGENTS.md` requires updating exactly these three files, and recent commits (`a593997c`, `9970eee8`) do modify them. Proceeding on the established practice.

- [ ] **Step 1: Fix `infra/README.md`**

Two errors: it points at `infra/docker/docker-compose.yml`, which does not exist (the dev stack is `compose.yml` at the repo root), and it calls Helm a stub though `infra/helm/pycaret/` has five templates. Replace the tree block and the "Local compose" section so that:
- the dev entry point is `docker compose up` from the repo root,
- `infra/docker/docker-compose.prod.yml` is documented as the production stack with its required `.env` variables,
- `helm/` is described as present-but-unverified rather than a stub,
- `Caddyfile` appears in the tree.

- [ ] **Step 2: Add the prod block to `.env.example`**

Append a commented section listing every variable the prod compose requires — `PYCARET_DOMAIN`, `PYCARET_ACME_EMAIL`, `PYCARET_PG_USER/PASSWORD/DB`, `PYCARET_S3_ACCESS_KEY/SECRET_KEY/BUCKET`, `PYCARET_JWT_SECRET`, `PYCARET_SECRETS_KEY`, `PYCARET_STORAGE_PUBLIC_ENDPOINT_URL`, `PYCARET_VERSION` — each with the generation command where one applies, copied from the validator messages in Task 2.

- [ ] **Step 3: Add the ADR**

Add an entry to the top of `docs/revamp/DECISIONS.md` dated 2026-08-10 covering:
- **`redis>=5.0` as a new optional dependency** (required by AGENTS.md's dependency-discipline rule) — why an extra rather than a core dep: the in-process executor stays the zero-dep default.
- **`prod` bundle extra** — why the deployment image installs a named bundle instead of listing extras in the Dockerfile.
- **Presign only against a reachable endpoint** — the three-row matrix and why the rule keys off the custom endpoint rather than the backend name.
- **`PYCARET_SECRETS_KEY` required in prod** — and why the rejected alternative (a shared `/data` volume) is worse: api and worker race to create the file, and the key is absent from every backup.

- [ ] **Step 4: Log the session in `STATUS.md`**

Add a `## 2026-08-10` section at the top. State plainly that the prod compose had never been executed and that three of its four backends could not have run. Correct the stale "Still open" line from the 2026-08-09 entry, which lists production infra as untouched. Record the smoke-test results from Task 6 by reference.

- [ ] **Step 5: Append release notes**

Add entries to `docs/revamp/release_notes_pycaret4.md` under a 2026-08-10 block, tagged per the AGENTS.md convention: `DEPS` (redis, prod extra), `FIXED` (Dockerfile extras, presigned URLs, migrations, Fernet key, healthchecks), `ADDED` (Caddy/TLS, `storage_public_endpoint_url`, prod validator), `BUILD` (image tags, log rotation), `DOCS`.

- [ ] **Step 6: Commit**

```bash
git add infra/README.md .env.example docs/revamp/
git commit -m "docs: record the prod stack work — ADR, status, release notes

Also fixes infra/README.md, which pointed at a compose file that does
not exist and called the Helm chart a stub although it has five
templates."
```

---

## Self-Review

**Spec coverage.** Every spec section maps to a task: topology and Caddyfile → Task 5; packaging → Tasks 1 and 4; presigned URLs → Task 3; secrets → Task 2; migrations, healthchecks, ports, CORS, image tags, log rotation → Task 5; the six-step end-to-end → Task 6; the files table's docs rows → Task 7.

**Type consistency.** `resolve_signing_endpoint(*, public_endpoint_url, endpoint_url) -> tuple[bool, str | None]` is defined in Task 3 Step 3, tested in Step 1 and consumed in `S3ObjectStore.__init__` in the same step. `storage_public_endpoint_url` is named identically in `config.py` (Step 4), `factory.py` (Step 5) and the tests. `_DEV_JWT_SECRET` is defined and referenced only within Task 2.

**Two things worth flagging to a reviewer.**

1. **Task 5's `worker` healthcheck uses `pgrep`**, which checks only that the process is alive — it does not prove the worker can reach Redis. A liveness probe was chosen over a readiness probe because the worker exposes no HTTP surface. Task 6 Step 5 is what actually proves the queue path works.

2. **The `migrate` service and `api` both build the same image**, so `docker compose up --build` builds it twice unless the build cache hits. It does hit in practice, but the first `--build` on a cold cache is slower than it looks.

**One known gap, accepted.** Let's Encrypt issuance is never exercised — local verification uses Caddy's internal CA via `PYCARET_DOMAIN=localhost`. The public-domain path is verified by configuration review only. Recorded in the spec's Risks section and to be repeated in Task 7's STATUS entry.
