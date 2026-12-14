# task-brand-sweep report (worktree sv2-int19, branch feat/studio-v2-int19)

Commits: d370dc6f (services), 767e71da (web), bb5097d5 (docs/site/hostnames) on top of f00b0312.
Submitted, not verified: vpsci `brand-ci1` (ALL), vpspy `brand-py1` (test_agency, compliance, compute_agents_hardening, run_shares, public_forms, email_verification, exports, error_codes, public_api). Awaiting controller.

## Changed
- Emails (mailer.py "your mymlflow account"), PDF /Producer in academy/pdf.py and model_report/pdfdoc.py, share page brand link (sharing/page.py), monitoring alerts (Slack/email subject), pred-schedule email, ONNX sandbox title, compute-agent messages/schema descriptions (OpenAPI), export file headers (bundle, notebook, python_script, serving Dockerfile/app templates, MLmodel README text, generated_by).
- Web en+es: errors, help/workspace, settings, studio, deploy.json (add-in step), ComputeTargetPicker/ComputeAgents/helpers comments.
- Docs: classify-images, image-classification, trust, sheets-and-excel (en+es), docs/compute-agents README en/es; `app.mlflow.es` -> `app.mymlflow.com` in all site docs and the endpoint.helpers test fixture; agents/client.py doc host; "an mymlflow" -> "a mymlflow".
- Tests updated: test_agency ("Made with mymlflow", it was already stale vs page.py), test_compliance, test_compute_agents_hardening, ComputeAgents.test.tsx.

## Already fine (no change needed)
- Old tile: `git grep "M60 247.11V141.56"` finds nothing; no tracked file has it.
- Rasters: apps/{web,site,learn}/public favicon.ico/svg, brand/favicon-*, apple-touch, mymlflow-icon-* are byte-identical across the 3 apps and match logo-tile.svg from the DOMAIN branch. No other png/ico exists under services/api or the add-ins (Excel/Sheets assets and email have no raster logos; add-in text already says mymlflow). Nothing regenerated (not needed).
- Share/pubform "Made with mymlflow", OG, learn/academy text, Excel manifest, MCP descriptions, OpenAPI title already done by DOMAIN.

## Kept on purpose
- @mlflow.es addresses; MLflow export format/feature (`mlflow` export_format, `_mlflow_model.zip`, mlflow_export.py references to the real mlflow package/`mlflow models serve`, tracking_compat); mlflow_es / mlflow_es_mcp packages, MLFLOW_* env vars, docker/DB/k8s names (`kubectl -n mlflow`, helm release, DB user `mlflow`), `mlflow@localhost` / `mlflow@example.com` sender defaults, installer (`[mlflow]` prefix, mlflowctl), localStorage/event keys, `mlflow-es` MCP server key in quickstart, engine comments, docs/revamp, legacy redirects in Caddyfile.mymlflow.example.

## Unsure (owner)
- `claude mcp add ... mlflow https://app.mymlflow.com/mcp` and `"mlflow": {` in api-keys, api/overview, mcp/server docs and packages/mcp-server/README (user-chosen label; web ConnectEditor and mcp/quickstart use `mlflow-es`).
- Default SMTP from address `mlflow@localhost` (mailer.py:122) and `mlflow@example.com` in docs.
- Doc/page slugs `what-is-mlflow` (links; renaming breaks URLs); docs/infra/learning-mlflow-es.md file name.
- docs/studio-v2/design-computeagent.md still says "mlflow server" (internal design note).
- Site/learn builds are not covered by vpsci (only apps/web).
