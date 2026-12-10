# Design: wire user ONNX into the sandbox (INT17, branch feat/studio-v2-int17)

## Problem
Tracking (user ONNX registered from code, then served) and compute agents (ONNX uploaded by a user's machine) both parse/run attacker bytes. On prod both are switched OFF (`tracking_onnx_enabled` unset, `agent_onnx_verify` empty) because the code ran inside the API container (secrets, DB URL). The sandbox service (no secrets, no network) exists on its own branch; this branch merges all three and routes both features through it.

## One routing rule (new module `onnx_sandbox/routing.py`)
Backend of a feature is `sandbox` | `local` | `off`:
- Flag explicitly off (`tracking_onnx_enabled=false`, `agent_onnx_verify=off`) -> `off` (always wins).
- `onnx_sandbox_url` set and flag on (explicit true / `sandbox` / `local`, or unset outside prod) -> `sandbox`.
- No URL: flag explicit on or unset-outside-prod -> `local` ONLY when `environment != prod`; in prod -> `off` (the old in-process path must never run next to the secrets).
- Unset in prod -> `off` (prod turns a feature on deliberately: URL + token + flag).
Agent flag values: `off` | `local` | `sandbox` (`sandbox` without a URL = off). `tracking_onnx_allowed` (shown to the web) = backend != off.

## Tracking
- Registration (`tracking/onnx_model.inspect_onnx`): sandbox -> `client.verify(bytes)` (refusal = coded `onnx_*` ApiError, passes through), signature gives inputs/outputs; no `onnx` import and no static walk in the API process. Under `user_slot(user.id)` and `ensure_model_quota(count of the workspace's ONNX models)`. Nothing is stored in the sandbox yet.
- Serving (`OnnxPipeline`): holds bytes + sha256; `predict` -> `client.predict(hash, inputs=...)`; on `onnx_model_not_loaded` -> `client.load(bytes)` once then predict again (so a wiped volume or a pickle moved to another host recovers). Outputs: arrays (null -> NaN) and maps (string keys; `predict_proba` accepts str(class)).
- `local` keeps `tracking/onnx_check.py` + `onnx_sandbox.OnnxWorker` unchanged (dev/tests).
- Not done: deleting a model in the sandbox when its pipeline is deleted (hash shared by identical bytes; the store has its own caps).

## Compute agents
- `agents/onnx_check.verify_mode()` -> off | local | sandbox. `verify_onnx_file(path)`: sandbox -> read the file (<= `onnx_sandbox_max_file_bytes`, else `rejected`), `client.verify`; verified = ok, rejected = refusal verdict or any non-transport coded error, unverified = sandbox off/unavailable/busy/timeout/misconfigured. Fixed sentences only (DETAILS).
- Result states are `verified | rejected | unverified | skipped`. `skipped` (bounded queue full, or mode off at admit time) is legitimate and stays; the hardening test now expects the 4-word set.
- Everything that asked "mode == local" now asks "mode != off".

## Config / infra
Settings: existing `onnx_sandbox_url`, `onnx_sandbox_token`, plus `onnx_sandbox_max_file_bytes` (50 MB). Compose: `onnx-sandbox` service (profile, internal network, mem 2g, concurrency 1, no secrets) already in docker-compose.prod.yml from onnxsandbox; api AND worker (serving runs there) get URL/token and join the sandbox network; `.env.example` documents `PYCARET_ONNX_SANDBOX_*`, `PYCARET_TRACKING_ONNX_ENABLED`, `PYCARET_AGENT_ONNX_VERIFY`. Other compose files: check and add the same way.

## Tests
Fake sandbox (object with verify/load/predict) injected through `get_client`, plus a real sandbox app behind `TestClient` for one end-to-end case; routing matrix; agent verdict mapping; tracking register/deploy/predict through the fake with the in-process worker proven NOT started and `onnx` never imported in the API path.
