# Task ENDPOINT report: one stable public URL per deployment

Branch `feat/studio-v2-endpoint` (worktree `.worktrees/sv2-endpoint`). Not pushed.

## Endpoint URL format
`POST https://app.mlflow.es/api/v1/deployments/{slug}/predict` body `{"rows":[{...}]}`
(also `POST /api/v1/inference/{workspace_id}/{model}/predict`, always-production alias).

## Findings
- Route already existed, but required a signed-in user in every mode. `X-API-Key` (predict scope) already worked for
  api-key mode; `public` mode still demanded a credential ("any signed-in user").
- `pycaret_server/demo.py` was never committed: the `.gitignore` rule `demo*.py` swallowed it, so a clean checkout
  of feat/studio-v2 cannot import the API. Fixed in its own commit (negation rule + file copied unchanged from the
  sv2-demo worktree). The branch that deploys to prod should be checked for this.

## Changes
API
- `auth/deps.py`: `OptionalUser` (None when no credential; a sent credential is still fully validated).
- `api/deployments.py`: both predict routes use it. Anonymous + public -> served (IP rate limit, not logged);
  anonymous + non-public or unknown slug -> identical 401 (no slug probing). `PredictResponse` model + request body
  schema/security (`{}` = anonymous allowed) in OpenAPI; example request from `openapi.py` kept.
- New `GET /deployments/{id}/endpoint`: absolute URL (`PYCARET_PUBLIC_URL`, else `PYCARET_PUBLIC_BASE_URL`, else request base),
  method, auth mode, required scope, cors flag, docs/openapi URLs, feature columns, example body (real sample row from the
  training data, else dtype placeholders).
- New `predict_cors.py` middleware: preflight + response CORS `*` (no credentials) on the two predict routes only,
  only when the deployment is `public` or `api-key`.
Web: `UseEndpointCard` (Overview tab; URL-only variant on Test tab): URL, method, per-mode auth text, CORS note,
"Create API key with predict scope" (creates the key via the existing API and shows it once, filled into snippets),
curl / Python (requests + mlflow_es SDK) / JavaScript snippets, docs + OpenAPI links; en/es.
Docs: en `guides/deployments/deploy-and-test.mdx` updated (modes table, "Use the endpoint from anywhere", JS tab, 401).

## Tests
`services/api/tests/test_deployment_endpoint.py`: api-key + predict key from cookieless client 200; no credentials 401;
read-only key 403; public no auth 200 (bad key 401); alias public; CORS preflight/response for public+api-key,
none for workspace/other routes; endpoint-info + OpenAPI. Web: `endpoint.helpers.test.ts`.

## Ops note
Set `PYCARET_PUBLIC_URL=https://app.mlflow.es` in prod so the card does not fall back to the internal request host.
Per-deployment OpenAPI doc was not added: OpenAPI carries a generic example; the per-model example is in `/endpoint`.

## TODO
- Spanish translation of `apps/site/content/docs/es/guides/deployments/deploy-and-test.mdx` (not touched).
- Release-notes entry in docs/revamp not added (docs/revamp is archival per CLAUDE.md).
