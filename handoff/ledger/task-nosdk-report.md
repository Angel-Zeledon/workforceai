# Task NOSDK report (branch feat/studio-v2-nosdk, worktree sv2-nosdk)

Owner rule: the service is exclusively the web app, the REST API and the MCP server. No Python SDK / client library / pip package of ours is mentioned.

## Changes
- apps/site: deleted docs/sdk/python.mdx (en+es); removed every "Python SDK" Tabs tab (curl and plain HTTP stay); monitoring tab now "HTTP (Python)" using `requests`; cards, links, nav group renamed to "MCP" (was "SDK and MCP"); changelog SDK entry removed; FAQ, what-is, index, overview ("Three ways to use mlflow"), MCP page (no longer "built on the SDK"), roles, algorithms, CORS note reworded; nginx 301 `/docs/sdk*` and `/es/docs/sdk*` -> `/docs/api/overview/` (static export has no Next redirects; sitemap and nav are generated from content, so nothing to edit; no llms.txt exists). sourceHash restamped (i18n status: only pre-existing stale `getting-started/tour` and `guides/pipelines/pipeline-studio`, untouched by this task).
- apps/learn: lesson `api-keys-and-sdk` retitled "API keys, API and MCP" (en/es), docs link now `mcp/server`, SDK example replaced by a curl example, three ways stated; step id and file name kept (course.json, services/api course.yaml unchanged). tour-the-app and mlops/monitoring reworded; docs-catalog `sdk/python` entry removed; Tabs doc comments. i18n status: 66 up to date.
- apps/web: monitor snippet is now plain HTTP (`buildMonitorSnippet`, `requests`), endpoint "Use this endpoint" Python snippet no longer shows `mlflow_es`; i18n keys `monitorTab.snippet`/`snippetFor` ("Python snippet"/"Fragmento de Python"), intro says "over HTTP"; tests updated.
- services/api: comments only (API consumers, existing clients, API key description). Export kits/bundle READMEs already only mention the open-source runtime (`pip install mlflow` for the MLflow model-dir export, `pip install -r requirements.txt`), kept.
- packages/mcp-server/README.md: intro states three ways; no longer "built on the SDK".
- AGENTS.md tree line for packages/sdk-python marked internal, unpublished. packages/sdk-python code untouched.

## Allowed remaining mentions (final grep)
- packages/mcp-server code, pyproject and README install commands (`./packages/sdk-python` is its internal dependency; imports `mlflow_es`): not user-facing docs.
- Step id `api-keys-and-sdk` (course.json, course.yaml, file names): kept stable on purpose.
- nginx redirect rule for the retired `/docs/sdk` URLs.
- services/api notebooks/docker.py comment (`pycaret_client` notebook image helper), third-party SDKs (Stripe, Onvo, BigQuery, LLM providers), internal docs/ planning files, packages/sdk-python itself, sdk-python tests.
- `uvx mlflow-es-mcp` / `pip install mlflow-es-mcp` in the MCP docs: that is the MCP server itself.

## Verification
- i18n status site/learn: as above. Academy catalog tests not run (yaml untouched).
- Web via vpsci on merged tree: TSC=0, 3 test files / 28 tests pass. ESLint reports one pre-existing error in src/nav/flowMemory.ts (`_gone` unused, from feat/studio-v2 merge, not touched here).
- Merged feat/studio-v2 (clean). MCP docs now hosted-only: https://app.mlflow.es/mcp, Streamable HTTP, `Authorization: Bearer <API key>`; no uvx/pip/stdio/mlflow-es-mcp in site, learn, web. packages/mcp-server/README marked internal, not published. Final grep for `uvx|mlflow-es-mcp|pip install` in user-facing content: zero (only requirements.txt kit text, backend optional-dependency error hints, and the internal mcp-server code/README remain).

Commits: 4 small commits, each with the required trailer.
