# task-computeagent report

Branch `feat/studio-v2-computeagent`, final commit `3d7b8df4` (never pushed). Design: `design-computeagent.md` (copy in `docs/studio-v2/`).

## Built
- Migration `c5a9e2d7b1f3` (head `b3e7c1a9d5f2`): `compute_agents`, `agent_artifacts`, `jobs.agent_id/heartbeat_at`, `trials.origin/agent_id`. Round trip up/down checked by `test_academy_exams.py::test_migration_is_the_single_head_and_round_trips` (41 passed).
- Server package `pycaret_server/agents/`: auth (tokens `mlfa_`, sha256 only), signing (HMAC URLs bound to agent+job+resource), service (claim, heartbeat, events, finish, sweep/requeue/fail), trust (artifact policy), onnx_check (isolated child), runner (same engine path as the hosted trial), client (agent loop). CLI `pycaret-server agent`; the image entrypoint maps `docker run <image> agent`.
- API: `api/compute_agents.py` (list/create/rotate/revoke + trial agent-artifacts list/download) and `api/agent_protocol.py` (`/agent/hello|claim|jobs/{id}/heartbeat|events|data|artifacts|finish`). `compute_agent_id` on run create and pipeline execute; dispatch assigns jobs to the agent (queue `agent`, never Redis or in-process). Sweeper in the scheduler plus on every claim.
- Limits/plan: `max_compute_agents` (free 1, pro 5, team 25; self-hosted setting 25), rate limits per agent and per IP on failed tokens, size caps, session-only create/rotate for API keys, demo accounts blocked, audit rows (middleware for management, `AGENT` rows for claim/upload/finish/requeue/loss).
- UI: Workspace settings > Compute (add with copy command shown once, list with status/CPU/GPU/RAM, new token, remove), Train step "Where to train" picker, help tips, en + es. Docs en + es in `docs/compute-agents/`.

## Tests (VPS, final commit)
- pytest: `test_compute_agents.py` 35 passed, `test_compute_agent_e2e.py` 4 passed (real agent loop in-process trains compare run lr+dt+baseline through TestClient), `test_error_codes.py` 7 passed, `test_academy_exams.py` 41 passed.
- vpsci2 ALL: tsc 0, eslint 0, vitest 206 files / 1858 tests passed (run on `ff8af0b3`; the later commit only touches Python).

## Not done / not verified
- Predict, plots needing the model, report, tune, blend/stack and deploy on the server for agent-trained models: refused (409 `agent_model_not_loadable`). Verified ONNX can be downloaded; serving ONNX from the API or from the user's agent is not built.
- Agent-only algorithm catalogue (deep learning) is not exchanged: the UI shows a GPU hint when a GPU agent is online, the model list is still the server's.
- A cancel is seen at the next heartbeat but the in-flight fit is not interrupted (the result is dropped).
- The onnx check test needs `onnx`/`onnxruntime` in the test image (it skips otherwise). The real docker image was not built or run here; `PYCARET_AGENT_DOCKER_IMAGE` default `mlflow-es/api:latest` is a placeholder.
- Network-less isolation of the ONNX child is not enforced by the OS (scrubbed env, rlimits, timeout, no code path to the network); a container-level network policy would add that.

## Decisions for the owner
1. Artifact safety policy: the server never unpickles any agent byte. Pickle quarantined under `agent-quarantine/`, `Trial.stored_path` stays NULL, model-loading routes and the loader functions refuse agent trials/locations. Only data (metrics, params, explain JSON, events; capped) and ONNX (checked in an isolated `python -I` child with rlimits/timeout, standard operator domains only) are accepted. Tradeoff: no hosted predict/deploy for these models yet.
2. Image name in the "add machine" command is a setting; set the real published image.
3. Heartbeat 90 s, 3 attempts, 1 h offline queue timeout, 24 h job cap, 512 MB model / 256 MB ONNX caps are defaults, all settings.
4. Plan limits chosen (1/5/25 agents) are placeholders like the other plan numbers.

## Round 2: security review fixes (commit after `git merge main`, migration re-chained after `c5f1a8d3e7b2`, single head)
All M1-M3 and should-fix items done, each with a test in `test_compute_agents_hardening.py` (38 tests). Highlights: uploads counted as stored bytes and refused from Content-Length before the body (staged in the artifact dir, one at a time per agent, purged on failed/requeued/abandoned/revoked/deleted); per-job event and byte budgets charged to the daily log budget; ONNX check queued in a bounded background pool (status `pending`), own private dir, rlimits set by the child, `unshare --net` when the host allows, external data refused everywhere, fixed sentences only; token checked before the failure limiter, `last_seen` throttled, data streamed with a 3-download cap; agent failure text never reaches run.error/mail/webhooks; results validated; conditional sweep/requeue; fail-closed plan limit; audit rows; `--env-file` commands for Linux/macOS and Windows with cap-drop, pinned tag, https-only agent URL, public_base_url required in prod; upload gate covers the agent routes (agent-token auth, per-kind caps, not public); nginx location with its own 520m cap and unbuffered requests.
Tests (VPS): hardening 38, compute_agents 35, e2e 4, upload_gate 20, error_codes 7, public_api 694, academy migration round trip 41 passed; vpsci ALL tsc 0, eslint 0, 216 files / 1953 tests passed.
Not possible inside a normal container: a second uid/chroot for the ONNX child (documented); OS-level network block depends on `unshare --net` being allowed.
