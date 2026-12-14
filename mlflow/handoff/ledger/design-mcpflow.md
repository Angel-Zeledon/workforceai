# design: MCPFLOW (the MCP as the main path for developers)

Branch feat/studio-v2-mcpflow. Goal: data to endpoint in 2-3 tool calls, no ML knowledge.

## What
Three tools added to the hosted MCP server (packages/mcp-server/mlflow_es_mcp, code in devpath.py + quick.py) and a "getting-started" MCP prompt.
- quick_train(target, csv_text | url | dataset_id, task?, time_budget_seconds, preview): uploads (CSV inline, safe_fetch URL, or an existing dataset), profiles it, infers the task from the profile's own suggested_task (reason returned; fallback = numeric with more than 20 distinct values -> regression), creates a pipeline spec (no steps, a small fast algorithm set sized to rows and budget, each entry recipe auto) in project "Quick train (MCP)", executes it with the data source id, polls up to the budget (max 110 s), returns top-5 leaderboard (algorithm, recipe, main metric, training seconds) + metric in words + baseline gap, or a run id.
- deploy_best(run_id, trial_id?, auth_mode workspace|api-key, model_name?, endpoint_slug?, preview): promote-suggestion name, register, deploy-suggestion slug, deploy, GET /agent-tools/{slug} for columns + example request (synthetic typical values, no rows), returns endpoint_url (public base URL), model block, snippets curl / fetch / python requests (key is always YOUR_API_KEY).
- explain_run(run_id): from stored run + trials only (no recompute): what won, runner-up, baseline, metric meaning, recipe notes, failures, next step.
Errors: _fail appends the API's code (from the JSON body) and a one-line fix by status.

## API
No new routes: pipeline-specs create/execute, data-sources upload/profile, runs, promote, deploy, agent-tools, *-suggestion. Auth, scopes, quotas, rate limits, demo refusal (mcp_gate + demo_restricted) are the REST API's.

## Web
Account > "Connect your editor" tab (?tab=editor): creates a key scoped read+write+predict (optional workspace), shows setup for Claude Code / Cursor / VS Code with the hosted URL (window origin + /mcp); key only in component memory. en+es, HelpTip workspace.mcpServer. Docs: docs/mcp/quickstart (en, es), tools table in mcp/server.

## Limits
CSV inline <= 2,000,000 chars, rows 20..200,000 (checked before any call); URL download cap = server's mcp_max_url_upload_bytes; wait <= 110 s; 2 concurrent downloads per process.

## Decisions / open questions
- quick_train and deploy_best act directly (no confirm round trip) to reach 2-3 calls; preview=true describes. Tool approval in the client is the human gate; the API still enforces scope and quota. Owner may want confirm back.
- Pipelines created by quick_train accumulate in one project; no cleanup tool (no delete tools by policy).
- "selects an existing key" is only a hint (secrets are not recoverable); the page creates a new key.
- Preflight notices are not persisted per run, so explain_run reports only recipe notes and failures stored on trials.
