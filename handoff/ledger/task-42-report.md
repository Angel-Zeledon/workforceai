# Task 42 report: deployment kits

Branch `feat/studio-v2-t42` (worktree sv2-t42), commit `c2ad783a`.

## What was built
- `services/api/pycaret_server/exports/kit.py`: composes `bundle.render` (no second exporter) and adds generated files.
- `services/api/pycaret_server/exports/serving/`: `app.py.txt` (FastAPI app), `Dockerfile.txt`, `serve.txt`, `dockerignore.txt`, `templates.py` (per-target manifests + README sections).
- Route: `GET /runs/{run_id}/trials/{trial_id}/export/kit?target=<docker|aws-ecs|aws-sagemaker|azure-containerapps|gcp-cloudrun|kubernetes>`; same auth/workspace check as the bundle route (`_trial_access`); 400 for bad/missing target. Added `format=pickle`; `joblib|pickle|onnx|bundle` documented as "download as-is".
- Serving app: `/health`, `/schema`, `/predict` (list or `{"records": [...]}`; 422 on missing/extra columns; 413 over `MAX_BATCH_SIZE`=1000; probabilities + classes for classifiers), SageMaker `/ping` + `/invocations` (JSON or CSV), no docs/debug, non-root (uid 10001). Monitoring hook off unless `PYCARET_MONITOR_URL` and `PYCARET_MONITOR_KEY` are set: stdlib urllib, bounded queue (drop on overflow), daemon flush thread, header `X-PyCaret-Monitor-Key`, body `{"records":[{features, prediction, probabilities, request_id, timestamp}]}`.
- No new dependency (Jinja2 not used; `{{TOKEN}}` replace). No ADR needed. Engine untouched.

## Kit file tree (target = kubernetes)
```
README.md              kit README (what's inside, API, steps)
BUNDLE_README.md       original portable-bundle README
pipeline.joblib
predict.py
input_schema.json
requirements.txt       bundle pins + fastapi==, uvicorn==
model.onnx             when convertible
app.py
Dockerfile
.dockerignore
serve
deploy/kubernetes/deployment.yaml
deploy/kubernetes/service.yaml
deploy/kubernetes/hpa.yaml
deploy/kubernetes/ingress.example.yaml
```
Other targets: `deploy/aws-ecs/task-definition.json`, `deploy/aws-sagemaker/sample-request.json`, `deploy/azure-containerapps/containerapp.yaml`, `deploy/gcp-cloudrun/service.yaml`; docker has no extra files.

## Tests
- `services/api/tests/test_deploy_kits.py`: 6 passed (not-integration) in 715s, plus the integration test below.
- Docker integration (`-m integration`, target docker): real `docker build`, run, health wait, `POST /predict`, non-root check, container + image removed in teardown (no `pycaret-kit-test*` leftovers).

```
DOCKER /predict -> {'predictions': [0], 'probabilities': [[0.9768070748033738, 0.02319278869310724, 1.3650351894722973e-07]], 'classes': [0, 1, 2]}
.
1 passed, 6 deselected in 1140.15s (0:19:00)
```

## Deviations / concerns
- Base image is `python:<minor>-slim` taken from the Python that fitted the model (3.12 here), not a fixed 3.13: pickles are version-sensitive.
- Only the docker target was built for real; other targets are verified by parsing and structure, not by deploying.
- Tests are slow on this machine (each test trains an iris trial).
- Monitoring uses urllib, not the `pycaret_monitor` SDK; controller can switch later.

## Release-notes text (for the controller; docs/revamp not edited)
- ADDED: Deployment kits. `GET .../export/kit?target=` returns one zip: the portable bundle plus a generated FastAPI serving app (`/health`, `/schema`, `/predict`, SageMaker `/ping` + `/invocations`), a non-root Dockerfile and manifests for Docker, AWS ECS Fargate, AWS SageMaker, Azure Container Apps, Google Cloud Run and Kubernetes, with copy-pasteable steps. Optional, off-by-default monitoring hook (`PYCARET_MONITOR_URL` / `PYCARET_MONITOR_KEY`).
- ADDED: `format=pickle` export. `joblib|pickle|onnx|bundle` documented as plain model downloads.
- TESTS: `test_deploy_kits.py`, including a Docker build/run integration test.
- INTERNAL: serving app lives only as a generated file in the kit; engine deploy helpers stay on the kill list.

---

## Fix round 1

Changes (all in `services/api/pycaret_server/exports/` + `api/runs.py` + `tests/test_deploy_kits.py`):
1. Body limit: `MAX_BODY_BYTES` (default 5 MB) enforced on Content-Length and on the streamed read for `/predict` and `/invocations` (JSON and CSV), 413.
2. `/schema` returns columns + dtypes only (never `sample_row`). README "Security" section (no auth, put behind ALB/API gateway/IAP/private ingress). Private defaults: docker binds 127.0.0.1, ECS `assignPublicIp=DISABLED` + ALB snippet, Azure `--ingress internal`/`external: false`, K8s `ClusterIP` with Ingress example marked OPTIONAL, Cloud Run `--no-allow-unauthenticated`.
3. Trust warning (pickle executes code on load) in kit README and route docstring.
4. No exception text in responses: model errors 500 "prediction failed - see server logs" (details logged); 422 only for validation (column names).
5. Azure: registry username/password via secret in YAML and `--registry-username/--registry-password` in README (consistent), `--name` passed to the yaml command.
6. Names: strictly `[a-z0-9-]`, <= 28 chars, alphanumeric ends (tested with `My_Model.v2`, hostile ids and 60-char ids); image tag `v-<trial id>` instead of `:latest`.
Minors: MODEL_ID escaped (json.dumps title, sanitized docstring/heading); `-d @sample.json` (sample.json added to every kit); K8s securityContext hardening, emptyDir /tmp, imagePullPolicy; async endpoints run prediction in the threadpool; `serve` listens on `${PORT:-8080}` and is now the container command (CMD/ENTRYPOINT), HEALTHCHECK honours PORT; `PYCARET_KIT_DIR` documented; monitor URL restricted to http(s); `--env-file monitor.env`; `envsubst`/`kubectl set image` instead of sed; PackageNotFoundError handled for pins; cross-workspace test; module-scoped fixture (one trial, all kits built once).

Deviation: the cross-workspace test asserts 403 (the existing `_require_access` answers "not a member of this workspace" with 403, shared by all run routes), not 404.

Commands and output:
```
uv run --package pycaret-server pytest services/api/tests/test_deploy_kits.py -q -m "not integration"
12 passed, 1 deselected in 477.23s
uv run --package pycaret-server pytest services/api/tests/test_deploy_kits.py -q -s -m integration
DOCKER /predict -> {'predictions': [0], 'probabilities': [[0.9768070748033738, 0.02319278869310724, 1.3650351894722973e-07]], 'classes': [0, 1, 2]}
1 passed, 12 deselected in 1172.72s (0:19:32)
ruff check + format --check: clean. No leftover containers or images.
```
The integration run now exercises `serve` (`CMD ["/app/serve"]`) and `/schema` shape inside the container.
