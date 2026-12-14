# WAVE14-DEVX report

Branch `feat/studio-v2-devx` (worktree `sv2-devx`), base int21 `8e3bde602`. Commits: models+migration, autolog, notebooks ssh/vscode, image digest, CLI/project/docs, ssh cap + conda pin, secrets flag + torch log_model, registry.

## Built
- **CLI** (`packages/sdk-python/mlflow_es/cli.py`, `cli_devx.py`, `devx.py`): run, submit, logs, jobs, runs list/get, artifacts, models, envs, init, servers start --ssh, ssh, ssh-config, ssh-proxy, code. Existing `runs submit NOTEBOOK_ID` unchanged.
- **Project format**: `project.py` (`mymlflow.yaml`, MLproject-style, typed parameters, entry points), `_miniyaml.py` own YAML subset parser (no PyYAML), `_pack.py` own gitignore-style matcher, deterministic zip, `git archive` of a ref, `_wsclient.py` own WebSocket client.
- **Image digest per run**: agent `env_image.py` (opt-in `MLFLOW_AGENT_BUILD_IMAGES`), server `dltrain/builds.py`, route `GET /training-environments/{id}/builds`, job `image`, run tags `mymlflow.image_digest` / `image_ref`, UI, MCP, docs.
- **VS Code / SSH**: see release notes; protocol `connect` / `ssh-ticket` / WS `/notebook-servers/{id}/ssh`.
- **Autologging**: statsmodels, torch hooks, Spark ML, feature importance.
- **Coordinator decisions (all done)**:
  1. SSH keep-alive cap: an open SSH session counts as activity for at most `idle_timeout_seconds` + `notebook_ssh_keepalive_max_hours` (default 12, 0 = SSH never keeps a server alive) after it first opened (`notebooks/servers.py: ssh_keeps_alive/touch_ssh`). The reaper, `stop_idle_notebooks` and the cost controls all work from `last_activity_at`, so they respect the same rule.
  2. Conda base pinned: default `condaforge/miniforge3:24.9.2-0`, override `MLFLOW_AGENT_CONDA_BASE_IMAGE`.
  3. Registry push: `training_registries` (one per workspace), `GET/PUT/DELETE /workspaces/{ws}/training-registry` (admin writes; password is a workspace Secret, never returned, only last 4), claim carries `environment.registry {url, username, password, known}`; agent logs in with `--password-stdin` into a temp DOCKER_CONFIG (removed after), pushes `<registry>/mymlflow-env:<hash20>`, reports `registry_ref/registry_digest`; other agents pull by digest, verify, else build. Failed push = warning. Password scrubbed from agent logs. SDK `training_registry`, MCP `get_training_registry`, UI panel in Settings > Environments (en+es), docs.
  4. `.env*`, `*.pem`, `id_rsa`, `id_ed25519` excluded from uploads by default; `--include-secrets-files` includes them and warns.
  5. Raw PyTorch: the SDK `log_model(..., package=...)` helper logs state_dict + `mymlflow-package/1` format.
- Docs en+es: training/cli, training/project-file, training/autologging, training/environments (images), notebooks README.

## Not done / limits
- Agent pins by id only (no name lookup); connections by id.
- Registry: one per workspace, basic auth (user + password/token) only; no cloud-IAM auth (ECR/GCR helpers), no image signing. Retention: the last N (`PYCARET_TRAINING_REGISTRY_KEEP_DIGESTS`, default 10) pushed digests per environment are kept; older ones are deleted from the registry best effort by the agent (registries that refuse DELETE just log), never a digest used by a job or run in the last 30 days. Agents without Docker ignore it. Conda is still not in the CUDA image.
- Raw torch loops log the model only when the user calls `log_model` (no end event to hook). Prophet/sktime not covered.
- SSH: no Kubernetes bridge, not in Helm/compose; dev (direct) runtime refuses SSH.
- MLproject: no project/workspace/compute keys (flags instead); MLflow-style `docker_env` volumes/env ignored.
- Test status: see the end of this file.

## Dependencies
None new in the SDK/server. Image-only: openssh-server (BSD) and code-server (MIT), optional build args.

## Env vars
Agent: `MLFLOW_AGENT_PUSH_IMAGES` (0 disables push/pull-by-digest; default on when the workspace has a registry), `MLFLOW_AGENT_BUILD_IMAGES`, `MLFLOW_AGENT_BASE_IMAGE`, `MLFLOW_AGENT_CONDA_BASE_IMAGE`, `MLFLOW_AGENT_GPU_BASE_IMAGE`, `MLFLOW_AGENT_BUILD_TIMEOUT`. Container: `MLFLOW_SSH_AUTHORIZED_KEYS_B64`. Server: `PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS` (12), `PYCARET_TRAINING_REGISTRY_KEEP_DIGESTS` (10), `PYCARET_TRAINING_REGISTRY_PROTECT_DAYS` (30). Retention columns on training_environment_builds: registry_deleted_at, registry_delete_tried_at, registry_delete_error (same migration).

## Migration
`c4e8a1d6b3f7`, down_revision `n1b3d5f7a9c2` (single head). Edited in place (never released) to add `training_registries`, `registry_ref/registry_digest` on `training_environment_builds` and `image_registry_ref/digest` on `training_jobs`.

## Seams
- `builds._tag_run` calls `repro_hook.record_run_repro(image_digest)` when the repro branch lands (no-op before).
- `devx.submit` goes through the public REST/SDK only; the scale branch's ExecutionBackend needs nothing here.
- Job env gets `GIT_COMMIT/GIT_DIRTY/GIT_BRANCH` (repro can read them).

## Owner questions
None open. Coordinator decisions applied: SSH keeps a server alive at most 12 h past idle (repro/costs idle-stop must call `servers.touch_ssh` / `ssh_keeps_alive`), conda base pinned (`condaforge/miniforge3:24.9.2-0`), optional registry push with pull by digest, `.env`/keys excluded unless `--include-secrets-files` (warns), one registry credential per workspace, registry retention as above.

## Test results
Not run yet: the shared test rig had every slot busy (devx-py1, devx-py2, devx-web1 queued and never started). Static checks only: ast.parse, json.load, no control bytes, single alembic head. Run at integration.
