# Task ONNXSANDBOX report

Branch feat/studio-v2-onnxsandbox (from production main 4212b486), commits 0ba2b878 and f299b768 (final). Design: design-onnxsandbox.md.

## Built
- `services/api/pycaret_server/onnx_sandbox/`: `service.py` (HTTP service), `child.py` (per-request limited child), `client.py` (API client).
- CLI: `pycaret-server onnx-sandbox [--host --port 8030]`.
- Settings: `onnx_sandbox_url` (empty = off), `onnx_sandbox_token` (SecretStr), client verify/predict timeouts.
- Routes: POST /verify, POST /load, POST /predict, GET/DELETE /models/{hash}, GET /healthz (open). Bearer token, constant-time compare, service refuses to start without a token of 16+ characters, no /docs.
- Every request = a fresh `python -I child.py` in its own session: RLIMIT_AS 2 GB, CPU, FSIZE 0, NOFILE, no core; scrubbed env; killed (process group) on timeout. The service process never imports onnx. Global concurrency 2 (then 503 busy). Store in its own volume by sha256, caps 200 models / 2 GB.
- Static checks: external data anywhere (graph, subgraphs, sparse, constants, attrs) reported first even inside a Loop body; functions; custom domains; node cap; op allowlist (no Loop/Scan/If/ConstantOfShape/Expand/Tile/Range/Resize); graph attributes on allowed ops; per tensor and total element caps from dims only; dim caps; only axis 0 may be dynamic; then ORT load for the signature.
- Client: timeouts, verify/load retry once on connect failure, predict never; 24 coded `onnx_*` errors with en+es in `apps/web/src/i18n/locales/{en,es}/errors.json`.
- Infra: `onnx-sandbox` service + `onnx-sandbox` internal network in `infra/docker/docker-compose.prod.yml` (opt-in profile), Dockerfile.api pre-creates /models (uid 10001), `.env.example` section.

## Tests (VPS, committed HEAD f299b768)
- test_onnx_sandbox_checks.py 20 passed; test_onnx_sandbox_service.py 30 passed; test_onnx_sandbox_client.py 13 passed; test_error_codes.py 7 passed. Total 70 passed.
- onnx and onnxruntime exist in the VPS test image (mlflow-pytest:base): nothing skipped.
- vpsci (web only changed the two errors.json): tsc 0, eslint 0, catalogLocalizer + hyperparams vitest 13 passed. Not run: vpsci ALL, or the other pytest files (no existing code path changed besides the 11 added settings lines and the CLI).
- Not runnable here: tests on Windows (rlimit and kill tests skip on non-POSIX).

## Common interface for the other branches
tracking `onnx_check.check/probe/OnnxWorker` and computeagent `verify_onnx_file` can both become `get_client().verify(bytes)` / `.load(bytes)` (+ `.predict(hash, rows=...)` for tracking). Compute-agent "unverified" = client raises `onnx_sandbox_unavailable`/`off`. Their branches were not modified; the allowlists in tracking and in `child.ALLOWED_OPS` are the same list.

## Not done / decisions for the owner
- Nothing in the API calls the client yet (belongs to tracking / computeagent).
- Image rebuild needed before first use: the /models dir comes from Dockerfile.api. Without a rebuild chown the volume to 10001 once.
- Memory sizing: container 4g, 2 concurrent children each capped at 2 GB address space (RSS is usually far lower). Adjust `PYCARET_ONNX_SANDBOX_MEMORY` / `_CONCURRENCY`.
- Identical bytes share one stored model; a caller deleting a hash affects other users of the same bytes: delete only when no row references the hash.
- Network isolation is the compose `internal: true` network, not `unshare` inside the container.
- I used the commit trailers of brief-common (Opus 5.5).

## For /opt/mlflow-es/compose.yml (standalone file, project mlflow-es)
Add to `.env`: `PYCARET_ONNX_SANDBOX_TOKEN=$(openssl rand -hex 32)`.

```yaml
services:
  api:
    # keep everything it has; add:
    environment:
      PYCARET_ONNX_SANDBOX_URL: http://onnx-sandbox:8030
      PYCARET_ONNX_SANDBOX_TOKEN: ${PYCARET_ONNX_SANDBOX_TOKEN}
    networks: [default, onnx-sandbox]   # plus whatever networks api already lists (e.g. mlflow-edge)

  onnx-sandbox:
    image: pycaret-api:studio-v2        # same tag as api (rebuilt image)
    entrypoint: ["pycaret-server", "onnx-sandbox", "--port", "8030"]
    user: "10001:10001"
    environment:
      PYCARET_ONNX_SANDBOX_TOKEN: ${PYCARET_ONNX_SANDBOX_TOKEN:?set it}
      PYCARET_ONNX_SANDBOX_MODEL_DIR: /models
      PYCARET_ONNX_SANDBOX_CONCURRENCY: "2"
    networks: [onnx-sandbox]
    volumes:
      - onnx-models:/models
    read_only: true
    tmpfs:
      - /tmp:size=512m,noexec,nosuid,nodev
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    mem_limit: 4g
    cpus: 2
    pids_limit: 128
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8030/healthz', timeout=4).status == 200 else 1)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 15s
    restart: unless-stopped

networks:
  onnx-sandbox:
    internal: true

volumes:
  onnx-models:
```
No ports, no /data, no other env (no DB URL, JWT, secrets key, payment keys). Rebuild the api image first (Dockerfile.api change), then `./dc.sh up -d onnx-sandbox api`.

---

# Review round (security review: CHANGES) - final commit 9de9abda

All tests on the VPS (label onnxsb4): checks 26, service 42, client 30, test_error_codes 7 = 105 passed. vpsci (errors.json only): tsc 0, eslint 0, 13 vitest passed.

Must-fix
- M1: ORT is given the canonical bytes re-serialized from the parsed proto (unknown fields dropped), never the upload; `session.load_model_format=ONNX`; files with `ORTM` at bytes 4..8 are refused (`not_onnx`). Tests: real ORT-format file refused, `_session` refuses to load it, canonical bytes differ from a padded upload.
- M2: on posix every setrlimit (AS, CPU, FSIZE, NOFILE, CORE) is applied and read back; failure makes the child answer `sandbox_misconfigured` before parsing, the service answers 503 and logs. Tests: unit (refused / silently ignored) and a real child whose hard AS limit is below the request. RLIMIT_NPROC NOT set: it counts every process of the uid (service threads included) and would break ORT threads; the cgroup `pids_limit: 128` covers it.
- M3: names <= 256 printable chars, <= 256 inputs/outputs (`io_too_big`), signature <= 256 KB before storing, every file in the volume (.json, .tmp) counts in the quota, client caps replies (2 MB; 24 MB for predict) while streaming.

Should-fix
- S1: no CAP_SETUID in the container, so no different uid for the child. Done instead: `harden_process()` (PR_SET_DUMPABLE 0, token popped from os.environ) so a same-uid child cannot read /proc/<pid>/environ or memory; the child gets a COPY of its model in its own 0700 scratch dir. Residual: a native-code escape could still list/delete the model volume (same uid). Documented in service.py and compose.
- S2: not solvable cleanly (the api must be reachable on that network). Sandbox is alone on an `internal: true` network with the api; accepted residual risk, commented in compose.
- S3: child stdout read in a reader thread with a cap (20 MB), killed on excess, pipes closed after kill.
- S4: concurrency 1, child cap 1536 MB, mem_limit 2g, `memswap_limit` = mem_limit, tmpfs 256m, 1 cpu.
- S5: a non-blocking ticket (concurrency + 2) is taken before the body is read; extra requests get 503 at once.
- S6: client helpers `user_slot(user_key)` (429 `onnx_user_busy`, per-process, `onnx_sandbox_user_slots`=1) and `ensure_model_quota(count)` (409 `onnx_model_limit`, `onnx_sandbox_max_models_per_user`=20). The features must call them.
- S7: `fullmatch` hash regex in service and client; the client refuses a bad hash before any request (404 `onnx_model_not_loaded`).
- S8: `/healthz` returns `{"ok": true}`.
- S9: predict re-checks the file's sha256 (500 `store_corrupt`) and re-runs every static check in the child.
- S10: client checks the returned hash equals sha256 of what it sent, parses `size` safely, validates outputs (list of dicts, name <= 256, kind array|maps, dtype <= 32, data a list, <= 5M values). Not done: row-count check of outputs (legit models have outputs that do not follow the row count); the UI must treat names as text.
- S11: allowlist by (domain, op); ML ops only in ai.onnx.ml. Pad kept (classic CNN exports use it; bounded by M2).
- S12: RecursionError -> 400; pipes closed after kill; the service logs refusals, timeouts and dead children (sha prefix, size, code) to stderr.

## Updated compose snippet (/opt/mlflow-es/compose.yml)
```yaml
  onnx-sandbox:
    image: pycaret-api:studio-v2
    entrypoint: ["pycaret-server", "onnx-sandbox", "--port", "8030"]
    user: "10001:10001"
    environment:
      PYCARET_ONNX_SANDBOX_TOKEN: ${PYCARET_ONNX_SANDBOX_TOKEN:?set it}
      PYCARET_ONNX_SANDBOX_MODEL_DIR: /models
      PYCARET_ONNX_SANDBOX_CONCURRENCY: "1"
      PYCARET_ONNX_SANDBOX_MEMORY_MB: "1536"
    networks: [onnx-sandbox]
    volumes: [onnx-models:/models]
    read_only: true
    tmpfs: ["/tmp:size=256m,noexec,nosuid,nodev"]
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    mem_limit: 2g
    memswap_limit: 2g
    cpus: 1
    pids_limit: 128
    healthcheck:
      test: ["CMD","python","-c","import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8030/healthz',timeout=4).status==200 else 1)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 15s
    restart: unless-stopped
```
(api service, networks and volumes blocks unchanged from the first snippet.)
