# Task 42: Deployment kits — Docker + AWS / Azure / Google Cloud / Kubernetes (API)

Owner (2026-11-11): users must be able to deploy their model on any platform
they choose, besides our server. Start with Docker, AWS, Azure, Google Cloud
and Kubernetes.

**Architecture constraint (binding):** the engine's old deploy helpers
(`create_docker`, `create_api`, `deploy_model`) are on the kill list
(`docs/revamp/KILL_LIST.md`) and must NOT come back. Everything here lives in
the control plane (`services/api/pycaret_server/exports/`) and builds on the
existing portable bundle (`exports/bundle.py`: pipeline.joblib, predict.py,
requirements.txt with pinned versions, input_schema.json, README, optional
model.onnx). The serving web app is a *generated file inside the kit*, never
an engine or server runtime dependency.

## Do
1. `exports/serving/` templates (Jinja2 if already a dependency, else
   `string.Template`): a minimal FastAPI app `app.py` for the kit with
   `GET /health`, `GET /schema` (input schema), `POST /predict` (JSON list of
   records → predictions + class probabilities for classifiers), input
   validation against input_schema.json (clear 422 on missing/extra columns),
   batch size limit, no debug mode, runs as non-root; optional monitoring hook
   (Task 43) enabled only when `PYCARET_MONITOR_URL` and `PYCARET_MONITOR_KEY`
   env vars are set — the hook must never break or slow predictions (async,
   bounded queue, drop on overflow, log).
2. `Dockerfile` (python:3.13-slim pinned by minor, pip install the bundle's
   pinned requirements + fastapi/uvicorn pinned, non-root user, HEALTHCHECK,
   `EXPOSE 8080`, `uvicorn app:app --host 0.0.0.0 --port 8080`), `.dockerignore`.
3. Target-specific files + a README section with exact, copy-pasteable steps:
   - **docker**: build/run/curl example.
   - **aws-ecs**: ECR push commands, ECS Fargate task definition JSON, service
     creation commands (aws cli), port 8080, health check.
   - **aws-sagemaker**: SageMaker-compatible container variant (`/ping`,
     `/invocations` on port 8080) + model/endpoint-config/endpoint commands.
   - **azure-containerapps**: ACR push + `az containerapp create` commands +
     YAML.
   - **gcp-cloudrun**: Artifact Registry push + `gcloud run deploy` + service.yaml.
   - **kubernetes**: Deployment (resources, readiness/liveness on /health),
     Service, HorizontalPodAutoscaler, optional Ingress example.
   Placeholders like `<AWS_ACCOUNT_ID>`, `<REGION>`, `<IMAGE_NAME>` clearly
   marked; never embed real credentials.
4. Route: extend the existing trial export route with
   `format=kit&target=<docker|aws-ecs|aws-sagemaker|azure-containerapps|gcp-cloudrun|kubernetes>`
   (or a sibling route if cleaner) returning one zip = bundle + serving app +
   Dockerfile + target files + README. Same auth/workspace checks as the
   bundle route. Also make sure `format=joblib|pickle|onnx|bundle` are all
   reachable and documented ("download the model as-is").
5. Tests: zip contents per target; generated YAML/JSON parse; the generated
   app imported and exercised with FastAPI TestClient (predict matches the
   pipeline's predictions, 422 on bad columns, /health, /schema, SageMaker
   /ping + /invocations); monitoring hook off by default and non-blocking when
   the endpoint is down. An `integration`-marked test that does
   `docker build` + run + curl /predict, skipped when Docker is unavailable
   (Docker exists on this machine — run it and report the output).
6. Release-notes text in the report; ADR text if you add any dependency.
