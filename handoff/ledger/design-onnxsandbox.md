# Design: ONNX sandbox (task ONNXSANDBOX, branch feat/studio-v2-onnxsandbox)

## What and why
User-supplied ONNX files (tracking: models registered from user code; compute agents: ONNX uploaded by a user's machine) are attacker-controlled bytes parsed by native code. The API container holds the DB URL, JWT/secrets keys, /data/.secrets and payment keys, so it must never parse or run them. This adds a separate internal service, "onnx-sandbox", that is the ONLY place that happens.

Existing ONNX code on the two feature branches (read, not modified):
- tracking: `tracking/onnx_check.py` (static walk + op allowlist), `onnx_sandbox.py` + `onnx_worker.py` (one long-lived rlimited child per model, JSON lines), run INSIDE the API container.
- computeagent: `agents/onnx_check.py` (child with scrubbed env, own tmp dir, optional `unshare --net`, verdict verified|rejected|unverified), also inside the API container.
Both can later be replaced by `onnx_sandbox.client` (same checks: allowlist, no external data in graph/subgraph/sparse/attribute tensors, no functions, no custom domains, caps). Their verdict words map to ours: verified = `ok:true`, rejected = `ok:false`+code, unverified = client error `onnx_sandbox_unavailable`/`off`.

## Shape
Same API image, different entrypoint: `pycaret-server onnx-sandbox` (FastAPI + uvicorn, port 8030). Package `pycaret_server/onnx_sandbox/`:
- `service.py` HTTP app, token auth, hashing, model store, child launcher. Does not import onnx.
- `child.py` plain script, one per request (`python -I child.py verify|predict <file>`), sets rlimits (AS, CPU, FSIZE=0, NOFILE, CORE) itself before importing onnx; stdin = JSON, stdout = one JSON line. Killed (whole process group) on wall-clock timeout; a crash/signal = "limits exceeded".
- `client.py` for the API.

## HTTP API (all but /healthz need `Authorization: Bearer <token>`)
- `POST /verify` raw ONNX bytes -> 200 `{ok, hash, size, signature, stats}` or `{ok:false, hash, code, reason}`. Nothing stored.
- `POST /load` same, and a verified model is stored as `<sha256>.onnx` + `.json` (signature) in the model volume. Idempotent. 507 `store_full`.
- `POST /predict` `{hash, rows | inputs}` -> `{ok, outputs:[{name, kind: array|maps, dtype, data}], elapsed_ms}`. `rows` = shorthand for a single-input model; `inputs` = `{name: nested list}`. NaN/inf come back as null; null goes in as NaN.
- `GET /models/{hash}` signature, `DELETE /models/{hash}`, `GET /healthz`.
Refusal of a file is a verdict (200, `ok:false`); transport problems use 4xx/5xx with `{ok:false, code, reason}`.

Refusal codes: not_onnx, empty_graph, external_data, functions, custom_domain, too_many_nodes, op_not_allowed(op), subgraph, tensor_too_large, dim_too_large, dynamic_shape, input_type, load_failed, out_of_memory, limits_exceeded.

## Static checks (child, protobuf walk, iterative, every nested message)
External data anywhere (graph/subgraph/functions/sparse/constant attrs) is found first and reported first, even inside a Loop body. Then: functions, custom domains (opsets and nodes), node count (20k), op allowlist (no Loop/Scan/If/ConstantOfShape/Expand/Tile/Range/Resize...), graph attributes on allowed ops, per-tensor (50M) and total (100M) element caps computed from dims (never from data), declared dims <= 10M, inputs must be tensors with a declared rank and only axis 0 may be dynamic. Then ORT loads the model (CPU provider, 1 thread, no arena) to prove it loads under the limits and to read the signature.

## Limits
Per request: child process, AS 2048 MB, CPU = timeout, no writes (FSIZE 0), scrubbed env, own cwd, no proxy. Upload <= 50 MB, predict body <= 16 MB, rows <= 10k, input values <= 2M, output <= 16 MB. Global concurrency 2 (waits 5 s then 503 `busy`). Store: 200 models / 2 GB. Timeouts: verify 30 s, predict 20 s (client waits predict+5 s).

## Auth and secrets
Shared random token, env `PYCARET_ONNX_SANDBOX_TOKEN` in both services; the sandbox reads only that and its own `PYCARET_ONNX_SANDBOX_*` limits, refuses to start without >=16 chars, compares in constant time. API setting `onnx_sandbox_url` (empty = off) and `onnx_sandbox_token` (SecretStr).

## Infra
compose service `onnx-sandbox` (profile, opt-in) in `infra/docker/docker-compose.prod.yml`; own `internal: true` network shared only with the api; read-only root, tmpfs /tmp, cap_drop ALL, no-new-privileges, uid 10001, mem/cpu/pids limits, volume `onnx-models` at /models (Dockerfile.api pre-creates /models owned by 10001), entrypoint overridden (the stock one writes secrets under /data).

## API-side client
`onnx_sandbox/client.py`: `get_client()`, `verify/load/predict/signature/delete/healthy`; `verify`/`load` retry once on connect failure, `predict` never; errors are `ApiError` with en+es strings (`onnx_*` codes in the web errors catalogue).

## Not done / open
- No route in the API calls it yet (tracking and computeagent will, on their branches).
- Network isolation of the child inside the container is by the compose network, not by `unshare`.
- A model hash is the identity: the same bytes uploaded by two users share one stored file (the caller keeps ownership; `DELETE` should be called only when no caller references the hash).
