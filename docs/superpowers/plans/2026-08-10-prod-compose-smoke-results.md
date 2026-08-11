# Prod Compose stack — end-to-end smoke test results

**Date:** 2026-08-10
**Branch:** `feat/prod-compose-tls` (HEAD `5aeb4d0a`)
**Stack:** `infra/docker/docker-compose.prod.yml`, `PYCARET_DOMAIN=localhost`
**Host:** Docker 28.5.1, 8 GB total memory (7.598 GiB visible to containers)

## Outcome

**DONE_WITH_CONCERNS.** The stack boots, and the Redis queue → standalone
worker → MinIO artifact → streaming download path executed end to end for
the first time. Steps 3–7 all pass, including the two that mattered most:
**5c** (the run went through Redis to the `worker` process, not the API's
in-process executor) and **7** (the trial download streams, 200 with a
non-zero body, rather than 410ing or 302ing to `minio:9000`).

Step 2 fails on one point: `worker` reports `unhealthy` forever. That is a
false negative in the healthcheck, not a dead worker — but it is a real
defect, and a second one sits behind it in the worker's Redis poll loop.
Neither was fixed; both are described below.

| Step | What it checks | Result |
|---|---|---|
| 2 | all services healthy / exited-0 | **FAIL** — `worker` permanently `unhealthy` (healthcheck cannot run); other 6 healthy, both one-shots exited 0 |
| 3 | HTTPS + `/healthz` through Caddy | **PASS** — `200 https` |
| 4 | `alembic_version` has one row | **PASS** — `a8b9c0d1e2f3`, 41 tables |
| 5a | bootstrap + token | **PASS** — 201, token issued, second call 409s |
| 5b | RunConfig payload from live schema | **PASS** (brief's URL corrected — see below) |
| 5c | run went through Redis to the worker | **PASS** — worker-only heartbeat key observed in Redis; no in-process fallback |
| 6 | artifact in MinIO | **PASS** — `runs/<run>/trials/dt.pkl`, 3.6 KiB (brief's `mc` invocation corrected) |
| 7 | trial download streams (Task 3's fix) | **PASS** — `200 3647`, no `Location` header, bytes sha256-identical to the DB record |

---

## First attempt (2026-08-10, HEAD `8b9dedbe`) — BLOCKED

Recorded because the history is worth more than the eventual green run.

The first execution of this brief never got past Step 1. `migrate` exited 1
and, because `api` gates on `migrate: service_completed_successfully` and
`worker`/`web`/`caddy` gate transitively on `api`, four services never left
`Created`. Steps 3–7 could not run at all.

Two independent, pre-existing defects were behind it. Both were invisible to
the test suite because it runs on SQLite only, and both are the same shape:
a migration that is correct for SQLite and wrong for PostgreSQL.

1. **Integer `server_default`s on `sa.Boolean()` columns.**

   ```
   sqlalchemy.exc.ProgrammingError: (psycopg.errors.DatatypeMismatch)
   column "enabled" is of type boolean but default expression is of type integer
   HINT:  You will need to rewrite or cast the expression.
   [SQL: CREATE TABLE git_repositories (... enabled BOOLEAN DEFAULT 1 NOT NULL ...)]
   ```

   SQLite has no real boolean type and accepts `DEFAULT 1`; PostgreSQL
   rejects it. Four sites — three on the upgrade path
   (`session30:189` `git_repositories.enabled`, `session30:370`
   `alert_rules.enabled`, `session32:78` `trials.is_best`) and one in a
   `downgrade()` body (`session28:194`) where it had never fired.

2. **A duplicate index creation, structurally different and hidden behind
   the first.** `session32` creates `ix_trials_status` twice — `index=True`
   on the column *plus* an explicit `create_index`. SQLite masks this
   because `env.py` only sets `render_as_batch` for SQLite; PostgreSQL
   fails with `DuplicateTable`.

Because PostgreSQL DDL is transactional, the whole chain rolled back and the
database was left with no tables at all — not even `alembic_version`.

Fixed in `b49348ef` (dialect-neutral `sa.true()`/`sa.false()`) and
`5aeb4d0a` (drop the duplicate `create_index`), both outside this task. The
results below are from the re-run on top of those.

The lasting lesson: **the migration chain had never been applied to
PostgreSQL.** A SQLite-only suite cannot see this class of defect, and both
instances were sitting in migrations that had shipped months earlier.

---

## Step 1 — Bring the stack up

```bash
docker compose -f infra/docker/docker-compose.prod.yml down -v   # clean slate
docker compose -f infra/docker/docker-compose.prod.yml up --build -d
```

Both images built (`pycaret-api:local`, `pycaret-web:local`). Ordering came
out as designed:

```
 Container pycaret-prod-postgres-1  Healthy
 Container pycaret-prod-minio-1  Healthy
 Container pycaret-prod-minio-bootstrap-1  Exited
 Container pycaret-prod-redis-1  Healthy
 Container pycaret-prod-migrate-1  Exited
 Container pycaret-prod-api-1  Started
 Container pycaret-prod-api-1  Healthy
 Container pycaret-prod-web-1  Healthy
 Container pycaret-prod-worker-1  Started
 Container pycaret-prod-caddy-1  Started
```

`migrate` log:

```
migrated postgresql+psycopg://pycaret:<redacted>@postgres:5432/pycaret to revision head
```

**PASS.**

---

## Step 2 — Wait for health and record it

```bash
docker compose -f infra/docker/docker-compose.prod.yml ps -a
```

Actual, after health had settled:

```
NAME                             STATUS
pycaret-prod-api-1               Up 7 minutes (healthy)
pycaret-prod-caddy-1             Up 7 minutes (healthy)
pycaret-prod-migrate-1           Exited (0) 7 minutes ago
pycaret-prod-minio-1             Up 8 minutes (healthy)
pycaret-prod-minio-bootstrap-1   Exited (0) 7 minutes ago
pycaret-prod-postgres-1          Up 8 minutes (healthy)
pycaret-prod-redis-1             Up 8 minutes (healthy)
pycaret-prod-web-1               Up 7 minutes (healthy)
pycaret-prod-worker-1            Up 7 minutes (unhealthy)
```

Six services healthy, both one-shots exited 0, `caddy` healthy (its
`--resolve` healthcheck passes as designed). **`worker` is `unhealthy`.**

**FAIL** — on the `worker` line only. It does not block anything: no service
depends on `worker`, and the run in Step 5c executed correctly through it.

### Finding 1 — the `worker` healthcheck can never pass

```bash
docker inspect pycaret-prod-worker-1 \
  --format '{{range .State.Health.Log}}ExitCode={{.ExitCode}} Output={{.Output}}{{"\n"}}{{end}}'
# ExitCode=127 Output=/bin/sh: 1: pgrep: not found
```

`docker-compose.prod.yml:160` uses
`pgrep -f 'pycaret-server worker' > /dev/null`. The API image is
`python:3.13-slim`-based and does not ship `procps`:

```bash
docker exec pycaret-prod-worker-1 sh -c 'command -v pgrep || echo ABSENT; command -v ps || echo ABSENT'
# pgrep: ABSENT
# ps: ABSENT
```

The process itself is alive and correct:

```bash
docker exec pycaret-prod-worker-1 sh -c 'cat /proc/1/cmdline | tr "\0" " "; echo'
# /app/.venv/bin/python /app/.venv/bin/pycaret-server worker --queues default
```

So this is a pure false negative: exit 127 every 30 s, forever. Its practical
cost is that `unhealthy` — the one signal an operator would page on — carries
no information for this service, and a genuinely dead worker would look
identical to a healthy one.

### Finding 2 — the worker's Redis poll raises on essentially every idle tick

The worker log is a wall of tracebacks. 70 occurrences of
`worker loop iteration failed` in ~450 s of uptime — one every ~6.4 s, which
matches the 5 s `BRPOP` timeout plus the loop's 1 s error sleep. Every one is:

```
Traceback (most recent call last):
  File ".../redis/_parsers/socket.py", line 64, in _read_from_socket
    data = sock.recv(socket_read_size)
TimeoutError: timed out

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "/app/services/api/pycaret_server/worker.py", line 454, in serve
    job_id = queue_redis.dequeue_job(queues, redis_url=redis_url, timeout=poll_interval)
  File "/app/services/api/pycaret_server/runs/queue_redis.py", line 53, in dequeue_job
    res = client.brpop(keys, timeout=timeout)
  ...
redis.exceptions.TimeoutError: Timeout reading from socket
```

`dequeue_job` is documented to "return the job id or None on timeout"
(`queue_redis.py:44`). It does not: on an idle timeout it raises. The
server-side `BRPOP` timeout and the client-side socket read deadline are
both 5 s with no margin, so the client's read deadline wins the race
essentially every time. `serve()`'s broad `except Exception` catches it,
logs, sleeps 1 s and re-polls, which is why the queue still works.

Two consequences worth a decision:

- **Observability.** Steady-state idle produces a traceback every ~6 s. Real
  worker faults will be buried in it, and the log volume is bounded only by
  the 10 MB × 3 rotation.
- **Possible job loss.** `BRPOP` is destructive server-side. If a job is
  pushed inside the window where the client has already given up on the
  read, Redis has removed the element and the reply lands on a connection
  the client is discarding. Not observed in this run — the single job was
  claimed correctly — but the shape of the bug allows it, and one job in a
  smoke test is not evidence that it cannot happen.

Neither finding was fixed; this task is a verification gate.

---

## Step 3 — Verify HTTPS and /healthz through Caddy

```bash
curl -sk -o /dev/null -w '%{http_code} %{scheme}\n' https://localhost/healthz
```

```
200 https
```

Caddy terminated TLS with its internal CA (`PYCARET_DOMAIN=localhost`) and
proxied through nginx to the API. **PASS.**

---

## Step 4 — Verify migrations actually ran

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T postgres \
  psql -U pycaret -d pycaret -c "select version_num from alembic_version;"
```

```
 version_num
--------------
 a8b9c0d1e2f3
(1 row)
```

Exactly one row. 41 tables in `public`. **PASS.**

---

## Step 5a — Bootstrap the instance and capture a token

The brief's body omits `workspace_name`, which `BootstrapRequest`
(`api/schemas.py:13`) requires (`min_length=1`); it was added.

```bash
curl -sk -X POST https://localhost/api/v1/setup/bootstrap \
  -H 'Content-Type: application/json' \
  -d '{"email":"smoke@example.com","display_name":"Smoke",
       "password":"smoke-verify-pw-1","workspace_name":"Smoke Workspace"}'
```

```
HTTP 201
```

The `-o` path in that first invocation was mine and was wrong, so the
response body was lost. The token was recovered from
`POST /api/v1/auth/login` with the same credentials:

```
HTTP 200
keys: ['access_token', 'expires_in', 'refresh_token', 'token_type']
access_token prefix: eyJhbGciOiJI...
```

Single-use behaviour confirmed by re-POSTing bootstrap with different
credentials:

```
HTTP 409
```

**PASS.**

---

## Step 5b — Read the exact run payload from the live schema

### The brief's URL does not work through the prod ingress

```bash
curl -sk -o /dev/null -w '%{http_code}\n' https://localhost/api/v1/openapi.json   # 404
curl -sk -o /dev/null -w '%{http_code}\n' https://localhost/openapi.json          # 200 — but see below
```

The `200` is misleading. `nginx.ui.conf` proxies only `/api/`,
`/api/v1/runs/` and `/healthz`; everything else hits the SPA fallback
`try_files $uri $uri/ /index.html`. So `/openapi.json` returns
`Content-Type: text/html` and the contents of `index.html`, and `/docs`
returns `200` with the same HTML.

**The OpenAPI document and the docs UI are unreachable through the public
ingress.** Whether that is intended (don't expose schema in prod) or an
oversight is a design call worth making explicitly — right now it is
implicit in an nginx fallback rule, and a client that trusts the status code
gets HTML where it expected JSON.

Read from inside the network instead:

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T api python -c \
  "import urllib.request,sys; sys.stdout.write(urllib.request.urlopen('http://127.0.0.1:8020/openapi.json').read().decode())"
```

### Resolved path and payload

```
POST /api/v1/experiments/{experiment_id}/runs
requestBody: {"required": true, "content": {"application/json":
              {"schema": {"$ref": "#/components/schemas/RunCreate"}}}}
```

`RunCreate` (no required fields; exactly one input source must be supplied):

| field | type | default |
|---|---|---|
| `plan` | string | `setup` |
| `model_id` | string \| null | — |
| `plan_params` | object | — |
| `sklearn_dataset` | string \| null | — |
| `data_inline` | array \| null | — |
| `data_source_id` | string \| null | — |
| `target` | string \| null | — |

### Fixtures created

Using the bundled `datasets/index.csv` sample `iris` (150 rows, multiclass,
target `species`) rather than an upload:

```bash
POST /api/v1/workspaces/{ws}/data-sources/from-sample  {"sample_name":"iris"}   → 201
POST /api/v1/workspaces/{ws}/projects                  {"name":"Smoke Project"} → 201
POST /api/v1/projects/{proj}/experiments
     {"name":"Smoke Experiment","task":"classification",
      "target":"species","data_source_id":"<ds>"}                                → 201
```

Run submitted with `plan=create` (one Trial, one Job — the cleanest signal
for Step 5c) and the fastest estimator:

```bash
POST /api/v1/experiments/{exp}/runs
     {"plan":"create","model_id":"dt","data_source_id":"<ds>","target":"species"}
```

```
HTTP 202
{'id': '9f261fce-cbe0-4357-84e6-4719a50ad061', 'status': 'queued', ...}
```

Terminal state after polling:

```json
{
    "id": "9f261fce-cbe0-4357-84e6-4719a50ad061",
    "status": "succeeded",
    "started_at": "2026-08-11T03:06:59.966150Z",
    "finished_at": "2026-08-11T03:07:04.581423Z",
    "duration_ms": 4615.273,
    "error": null,
    "leaderboard": [
        {"Model": "dt", "Accuracy": 0.9091, "AUC": 0.9286, "Recall": 0.9091,
         "Prec.": 0.9273, "F1": 0.9076, "Kappa": 0.8625, "MCC": 0.8735}
    ]
}
```

**PASS.**

---

## Step 5c — Verify the worker executed it, not the API

### The queue was really used

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T redis \
  redis-cli keys 'pycaret:*'
```

```
pycaret:job:eee8b70d-c017-4063-82ab-e842565e21eb:heartbeat
```

**PASS**, and this is the conclusive assertion. That key is written by
`queue_redis.heartbeat`, whose only caller is `worker._claim_and_run`
(`worker.py:548`). The API's in-process executor
(`orchestrator.submit_trial_job`) never writes it. Its presence therefore
proves the standalone `worker` container claimed the Job off Redis.

The key matches the Job row exactly:

```
                  id                  | kind  |  status   |  queue  | attempts
--------------------------------------+-------+-----------+---------+---------
 eee8b70d-c017-4063-82ab-e842565e21eb | trial | succeeded | default |       1
   started_at 2026-08-11 03:06:59.464465+00
  finished_at 2026-08-11 03:07:04.633557+00
```

(`locked_by` is NULL because `_finish_job` clears the stamp on success.)

A 1 Hz sampler running across the submit window caught the key live, so the
evidence is not an artifact of when the command happened to run:

```
03:07:01 pycaret:job:eee8b70d-...:heartbeat
03:07:03 pycaret:job:eee8b70d-...:heartbeat
...
03:07:16 pycaret:job:eee8b70d-...:heartbeat
```

Worth knowing for anyone repeating this: **both `pycaret:*` key families are
transient.** `pycaret:queue:default` is a LIST that Redis deletes the moment
the worker `BRPOP`s it (never observed non-empty here — the worker drained it
instantly), and the heartbeat key is set once with a 60 s TTL and never
refreshed. Run the command more than ~60 s after the job finishes and it
returns empty for a run that went through Redis perfectly.

### The API did not execute in-process

```bash
docker compose -f infra/docker/docker-compose.prod.yml logs api | grep -i "running in-process\|enqueue failed"
# (no matches)
```

`dispatch.py:325` logs `redis backend selected but enqueue failed; running
in-process` on fallback. It never fired. The API log for the window contains
only HTTP lines — `POST .../runs → 202 Accepted`, then `GET /runs/{id}` polls.

### Concern — the worker logs nothing about claiming the Job

The brief expects "worker logs show it claiming and executing the Job". They
do not. `worker.py` logs the claim path at `INFO`
(`_log.info("worker %s starting; queues=%s ...")`, and the release path), but
no logging level is configured in the container, so Python's default `WARNING`
threshold drops all of it. The only worker output is the entrypoint banner and
the `ERROR`-level tracebacks from Finding 2.

The Job therefore executed correctly but **left no positive trace in the
worker's own logs** — the evidence above had to come from Redis and Postgres
instead. For a background worker whose whole job is to be observable from
outside, that is a gap worth closing.

---

## Step 6 — Verify the artifact landed in MinIO

The brief's command does not work; the `local` alias baked into the
`minio/minio` image is unauthenticated (enough for the container's
`mc ready local` healthcheck, not for `mc ls`):

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T minio \
  mc ls --recursive local/pycaret-artifacts
# mc: <ERROR> Unable to list folder. Access Denied.
```

With an authenticated alias (credentials read from the container's own env,
which is where Compose puts the values from `infra/docker/.env`):

```bash
docker compose -f infra/docker/docker-compose.prod.yml exec -T minio sh -c \
  'mc alias set probe http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null \
   && mc ls --recursive probe/pycaret-artifacts'
```

```
[2026-08-11 03:07:04 UTC] 3.6KiB STANDARD runs/9f261fce-cbe0-4357-84e6-4719a50ad061/trials/dt.pkl
```

The run's pickled pipeline is there, at the key layout
`runs/<run_id>/trials/<model_id>.pkl` that `orchestrator.py:657` writes, and
its mtime matches the run's `finished_at`. **PASS.**

---

## Step 7 — Verify the trial download streams instead of dead-redirecting

```bash
curl -sk -o /tmp/pipeline.pkl -w '%{http_code} %{size_download}\n' \
  -H "Authorization: Bearer $TOKEN" \
  https://localhost/api/v1/runs/$RUN_ID/trials/$TRIAL_ID/download
```

```
200 3647
```

Headers, with redirects **not** followed:

```
HTTP/1.1 200 OK
Content-Disposition: attachment; filename="dt.pkl"
Content-Type: application/octet-stream
```

No `Location` header, so no 302 to `minio:9000`; not a 410. **PASS — this is
Task 3's fix working under real conditions.**

Corroboration that the bytes are the real artifact and not an error body:

```
first bytes: b'\x80\x05\x954\x0e\x00\x00\x00\x00\x00\x00\x8c\x10skl'   # pickle protocol 5
downloaded sha256: e4af0eb71c00464c3e581bee5413f54d8162420b92e5e684cfe885999de0b9a8
```

and the `trials` row in Postgres:

```
 model_id |  status   | stored_path                                                       | sha256           | size_bytes
----------+-----------+-------------------------------------------------------------------+------------------+-----------
 dt       | succeeded | s3://pycaret-artifacts/runs/9f261fce-.../trials/dt.pkl            | e4af0eb7...b9a8  |       3647
```

Downloaded length and sha256 are identical to the recorded artifact. The
object round-tripped byte-for-byte from the worker, through MinIO, through
the API's streaming branch and out via Caddy.

The streaming branch was reached — rather than the redirect branch — because
`resolve_signing_endpoint` refuses to presign a custom endpoint that has no
`PYCARET_STORAGE_PUBLIC_ENDPOINT_URL`, which is exactly this stack's
configuration. Confirmed directly: `store.presigned_url(<uri>)` returns
`None` here.

**Minor, noted in passing:** `GET /runs/{id}/trials` serialises
`stored_path: null` even though the column holds the `s3://…` URI. Only the
list projection is affected — the download endpoint reads the column
directly and works. Not investigated further.

---

## Summary of open findings

Nothing here was fixed; all of it predates this task's changes.

1. **`worker` healthcheck is unrunnable** — `pgrep` is not in the API image,
   so the check exits 127 forever and `worker` is permanently `unhealthy`.
   Either install `procps` or use a check that does not need it.
2. **`queue_redis.dequeue_job` raises on idle timeout** instead of returning
   `None` as documented — ~70 tracebacks per 450 s at idle, and a
   theoretical job-loss window on destructive `BRPOP`.
3. **The worker emits no INFO-level logs** in the container, so a
   successfully claimed and executed Job leaves no positive trace in
   `docker compose logs worker`.
4. **`/openapi.json` and `/docs` return the SPA's `index.html` with `200`**
   through the prod ingress, because nginx's SPA fallback catches anything
   outside `/api/`, `/api/v1/runs/` and `/healthz`.
5. **`pycaret-server doctor` reports `storage OK` from the local
   filesystem** regardless of `storage_backend` (`cli.py:_doctor` probes
   `settings.artifact_dir` and never consults the object store). On this
   MinIO-backed stack it printed `storage OK dir=/data/artifacts`, and would
   print the same with MinIO unreachable. Its DB and Redis lines are genuine.
6. **Cosmetic:** every containerised `pycaret-server` invocation prints a
   `PermissionError: '/app/logs.log'` traceback from
   `packages/engine/pycaret/internal/logging.py:150` — the engine tries to
   attach a `FileHandler` in a directory the non-root user cannot write.
   Degrades to a warning.

Corrections to the brief's own commands, for whoever re-runs this:

- Step 5a's bootstrap body must include `workspace_name`.
- Step 5b's URL is `/openapi.json` on the API itself, not
  `https://localhost/api/v1/openapi.json` (404) — and not
  `https://localhost/openapi.json` either, which returns HTML with a `200`.
- Step 6's `mc ls` needs an authenticated alias first.
- Step 5c's `redis-cli keys` must be run within ~60 s of the job finishing,
  or it returns empty for a perfectly healthy run.

## Teardown

```bash
docker compose -f infra/docker/docker-compose.prod.yml down
```

Volumes retained (`down`, not `down -v`). Re-running the smoke test on the
retained Postgres volume will 409 at Step 5a, since the instance is already
bootstrapped — start from `down -v` for a clean repeat.
