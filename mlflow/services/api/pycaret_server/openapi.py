"""Public OpenAPI document and docs pages of the mymlflow REST API.

The schema FastAPI generates from the routers is post-processed here, in one
place, so routers stay untouched: product title + description, tag
descriptions, the two auth schemes, the shared ``Error`` schema with the
standard 401 / 403 / 404 / 422 / 429 responses, rate-limit and idempotency
headers, and request / response examples for the endpoints the quickstart
uses.

Docs are served under ``/api/`` (``/api/docs``, ``/api/redoc``,
``/api/v1/openapi.json``) because the web container's nginx proxies only
``/api/`` to the API, which makes them reachable on the production host with
no ingress change; the historical root paths (``/docs``, ``/redoc``,
``/openapi.json``) stay as aliases. Every docs route is a public ``GET`` that
renders the schema only: no secrets, no settings, no data.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse

from pycaret_server.auth.deps import API_KEY_HEADER

OPENAPI_URL = "/api/v1/openapi.json"
DOCS_URL = "/api/docs"
REDOC_URL = "/api/redoc"

API_TITLE = "mymlflow API"

API_DESCRIPTION = f"""
REST API of [mymlflow](https://labs.mymlflow.com): upload data, train and compare
models, deploy them and get predictions, from any language.

## Base URL and versioning

Every endpoint lives under **`/api/v1`** (for the hosted service:
`https://labs.mymlflow.com/api/v1`). Within `v1`, changes are additive only: new
endpoints, new optional request fields and new response fields may appear, so
clients must ignore unknown fields. Removing or renaming a field or endpoint,
or changing its meaning, ships as `/api/v2`, with `v1` kept running alongside
for at least 6 months after the announcement. Endpoints marked *deprecated*
in this document keep working until the next major version.

## Authentication

Create a key in the app under **Account > API keys** (`/account/api-keys`)
and send it in the `{API_KEY_HEADER}` header (an older header name, listed as
`LegacyApiKeyAuth` below, is still accepted). The web app uses short-lived
`Authorization: Bearer` tokens; if both are sent, the bearer token wins.

A key acts as the user who created it and sees exactly the workspaces and
projects that user can see, with the same roles. Its **scopes** narrow that
further:

| Scope | Grants |
|---|---|
| `read` | every `GET` endpoint |
| `write` | everything `read` and `predict` grant, plus every create / update / delete |
| `predict` | deployment inference only: `POST /deployments/{{slug}}/predict`, `POST /inference/{{workspace_id}}/{{model}}/predict`, batch jobs, `GET /agent-tools` and the deployment's input schema |
| `admin` | installation-admin endpoints (`/admin/*`); platform administrators only |

A key created without scopes is read-only. A key created with a `workspace_id`
is limited to that workspace (other workspaces, account and administration
endpoints answer `403` / `404`); use one per agent or integration. Creating keys,
changing the password, exporting or deleting the account and billing checkout
need an interactive session and refuse API keys. Keys of accounts whose email
is not verified yet are refused (`403`, `detail.code` = `email_unverified`).

## Errors

Every error is JSON with a `detail` field: a human-readable string; for
request validation errors (`422`) a list of `{{loc, msg, type}}` objects; and
for errors a client must branch on, an object `{{code, message}}` (today:
`email_unverified`).
`401` means the credential is missing, invalid, expired or revoked; `403` that
it is valid but lacks the scope or role; `404` that the resource does not
exist *or is not visible to you* (ids of other tenants are never confirmed).

## Rate limits

Requests made with an API key are limited per key (600 per minute by
default). Every API-key response carries `X-RateLimit-Limit`,
`X-RateLimit-Remaining` and `X-RateLimit-Reset` (seconds until a slot frees
up); a `429` adds `Retry-After` (seconds).

## Idempotency

`POST /experiments/{{id}}/runs` and `POST /deployments/{{ref}}/batch` accept an
`Idempotency-Key` header (any unique string up to 255 characters, e.g. a
UUID). Retrying with the same key within 24 hours returns the resource the
first call created, with `Idempotent-Replayed: true`, instead of creating a
second one. Reusing a key with a different request (for batch jobs: another
file) is a `422`; a retry while the first call still runs is a `409`. A claim
left by a call that died expires within two minutes.

## Pagination

Most list endpoints return the whole collection as a JSON array. Endpoints
that can grow without bound (audit logs, alerts, prediction logs, retrain
decisions, comments) take `limit` and `offset` query parameters; the ones that
return an object report the `total` next to `items`.
""".strip()

TAGS: list[dict[str, str]] = [
    {"name": "auth", "description": "Sign-in, the current user and account settings."},
    {"name": "sso", "description": "Single sign-on for a workspace through its own OpenID Connect identity provider."},
    {"name": "saml", "description": "SAML 2.0 single sign-on for a workspace: identity provider settings, SP metadata, sign-in and the assertion consumer service."},
    {"name": "scim", "description": "SCIM 2.0 provisioning of a workspace's people and groups by an identity provider (workspace SCIM token), and the tokens themselves."},
    {"name": "mfa", "description": "Two-factor authentication: authenticator apps, security keys, recovery codes, the second sign-in step and the admin reset."},
    {"name": "workspace-roles", "description": "Workspace permissions: the role matrix, your permissions, custom roles and identity-provider group mappings."},
    {"name": "workspace-security", "description": "A workspace's sign-in policy: required two-factor and group role sync."},
    {"name": "api-keys", "description": "Create, list and revoke personal API keys."},
    {"name": "compute-agents", "description": "Your own machines that train for a workspace: add, list, new token, remove."},
    {"name": "managed-compute", "description": "Kubernetes clusters, compute pools that scale to zero, spot nodes, project quotas and usage."},
    {"name": "compute-agent", "description": "The protocol a compute agent speaks (agent token only): claim jobs, heartbeats, data, uploads, results."},
    {"name": "training", "description": "Training from code: versioned environments, training jobs on your own compute agents (multi-GPU and multi-machine), model packages for PyTorch, TensorFlow, Hugging Face, XGBoost, LightGBM, CatBoost, scikit-learn and ONNX, imports, serving on an agent."},
    {"name": "inbox", "description": "Your notifications (the bell), what you follow, your email settings, and the chat or paging routes of a workspace (Slack, Teams, PagerDuty)."},
    {"name": "activity", "description": "What changed: the timeline of a workspace, a project or one item, filtered to what you can read."},
    {"name": "approvals-inbox", "description": "Every approval waiting in a workspace in one list (model go-live, challenger promotion, validation, registry promotion, ownership transfer, agent tool calls, assistant suggestions); each item names the route that decides it."},
    {"name": "workspaces", "description": "Workspaces: the tenancy boundary."},
    {"name": "workspace-members", "description": "Who belongs to a workspace, and their role."},
    {"name": "workspace-ownership", "description": "Hand a workspace to a new owner: propose, accept, decline, cancel, and the support recovery path."},
    {"name": "projects", "description": "Projects group experiments inside a workspace."},
    {"name": "project-members", "description": "Per-project roles."},
    {"name": "experiments", "description": "Experiments: a task, a target and its runs."},
    {"name": "runs", "description": "Train models: submit a run, follow it, read the leaderboard."},
    {"name": "trials", "description": "One trained model of a run."},
    {"name": "reproducibility", "description": "What a run was trained on, with and where (data hash, code commit, environment, seeds, hardware), environment lock files, and re-running a run to compare."},
    {"name": "costs", "description": "Cost of your own compute: unit prices per target, usage and cost by project, user and day, budgets with alerts, idle resources, CSV export."},
    {"name": "data-sources", "description": "Upload files or register datasets to train on."},
    {"name": "data-catalog", "description": "Connections, secrets, datasets and lineage."},
    {"name": "connectors", "description": "The catalogue of every source you can connect to (files, databases, cloud services, NoSQL, warehouses, APIs) and the schema browser of a connection."},
    {"name": "sample-datasets", "description": "Bundled sample datasets and quickstart."},
    {
        "name": "onboarding",
        "description": "Guided first run per persona (data engineer, scientist, analyst, ML engineer, agentic engineer): steps that tick from the workspace's real data, skipped steps and tours seen, and one small sample pack each.",
    },
    {"name": "deployments", "description": "Serve models and get real-time predictions."},
    {"name": "reason-codes", "description": "Adverse-action reason codes: map model inputs to customer-facing reasons (English and Spanish), give the top reasons for every denied decision, check they are informative and stable, and print a notice of reasons."},
    {"name": "recommenders", "description": "Product recommenders: suggest what to offer each customer, with an offline test against best sellers."},
    {
        "name": "automl",
        "description": "AutoML runs: modes (quick, autopilot, comprehensive) with model and time budgets, leaderboard insights and recommendations, the search log, a model's blueprint, side-by-side compare, quick challenger deploy and forecast backtests.",
    },
    {"name": "challengers", "description": "Try a second model next to a deployment's live one: shadow or split traffic and compare."},
    {"name": "evidence", "description": "Evidence packs for auditors: a signed ZIP per deployment and period (identity, documents, approvals, deployment history, audit entries), its verification, and the audit-log hash chain. Documentation support, not a certification."},
    {"name": "compliance", "description": "EU compliance pack: model card, AI risk self-assessment and prediction record keeping. Documentation support, not legal advice."},
    {"name": "actions", "description": "Rules that send a message (Slack, Telegram, Zapier, Make, n8n, a signed webhook or email) when a prediction finishes, drift is found, retraining ends or a deployment fails."},
    {"name": "validation", "description": "Model validation reports for credit-scoring and fraud models (discrimination, calibration by band, rank ordering, PSI/CSI stability, segments, sensitivity) and scheduled monitoring reports. Evidence for your model risk review, not a certification."},
    {"name": "model-approvals", "description": "Ask for a second person to approve a model before it goes live, and decide those requests."},
    {"name": "model-validation", "description": "Independent validation of a model before it goes live: validators, findings, decisions, emergency overrides and the evidence trail."},
    {"name": "analyst-reports", "description": "Scheduled reports and threshold alerts: a governed metric or a saved question is rendered on a timetable and delivered as an HTML mail with a CSV attachment and/or a signed webhook event, with a run history, send now, pause and resume."},
    {"name": "prediction-schedules", "description": "Score a data source on a timetable and deliver the result by email, webhook or link."},
    {
        "name": "images",
        "description": "Image classification: upload a ZIP of labelled photos, prepare them, "
        "train a classifier and classify new photos over HTTP.",
    },
    {
        "name": "ui-state",
        "description": "The caller's own shell state: persona preset, recently opened items, pins and sidebar groups.",
    },
    {
        "name": "project-state",
        "description": "Per-user state of a project, such as the last step reached.",
    },
    {
        "name": "agent-tools",
        "description": "Deployed models an agent may call, with their columns and a "
        "JSON-schema tool manifest per deployment.",
    },
    {
        "name": "agent-runtime",
        "description": "AI agents: versioned specs, a tool registry with risk classes, runs with "
        "step budgets and timeouts, human approval of write and destructive tool calls, and a "
        "trace per run; triggers, publishing with a regression gate, conversation and long-term "
        "memory, task-set evaluations, an optional identity of the agent, and cost per agent.",
    },
    {
        "name": "notebook-collab",
        "description": "Live co-editing of notebooks: a WebSocket relay with presence, saved snapshots, "
        "restore, and comments on cells. Off unless the install switches it on.",
    },
    {
        "name": "agent-hooks",
        "description": "Inbound webhooks that start an agent, authenticated by the trigger's secret.",
    },
    {
        "name": "agent-gateway",
        "description": "Published agents in the OpenAI chat format (base URL /llm/v1/agents/{alias}).",
    },
    {
        "name": "agent-public",
        "description": "Hosted chat page and embeddable widget of a published agent (embed token).",
    },
    {"name": "batch-predictions", "description": "Score whole files against a deployment."},
    {
        "name": "integrations",
        "description": "Cloud buckets, Databricks, Hugging Face, Weights & Biases and Comet: browse and export files, import datasets, models and runs, push models. Also a deployed model from Google Sheets and Excel: the script, the add-in and a sample sheet.",
    },
    {"name": "external-deployments", "description": "Monitor models served outside mymlflow."},
    {"name": "evaluations", "description": "Check a live model against a file of cases whose real results you already know."},
    {"name": "registry", "description": "Registered models and their versions."},
    {"name": "registry-governance", "description": "Aliases such as @champion, copying a model version to another workspace, signed bundles between installations (export, inspect, import, trusted keys) and GitHub commit statuses for registry events."},
    {"name": "lineage-governance", "description": "Column-level lineage of models and recipes, the impact of a source column, transfers across workspaces, OpenLineage JSON export and emit, and publishing to Unity Catalog or Microsoft Purview."},
    {"name": "audit-streams", "description": "Stream a workspace's audit log to syslog, an HTTPS endpoint (JSON or Splunk HEC) or S3 with Object Lock."},
    {"name": "monitoring", "description": "Deployment metrics and alert rules."},
    {"name": "drift", "description": "Data-drift reports."},
    {"name": "drift-alerts", "description": "Drift thresholds and alerts."},
    {
        "name": "fairness",
        "description": "Fairness at the decision: approval and error rates per group, test-only protected columns, scheduled checks and the summary for validation reports.",
    },
    {"name": "retraining", "description": "Guarded scheduled retraining."},
    {"name": "pipeline-specs", "description": "Visual pipeline definitions."},
    {
        "name": "autofe",
        "description": "Automatic feature engineering: propose new columns and measure which ones help.",
    },
    {
        "name": "backtests",
        "description": "Check a model on new labelled data: metrics next to the original ones, a verdict, the business view and drift.",
    },
    {"name": "pipeline-steps", "description": "Catalog of pipeline steps."},
    {"name": "pipeline-templates", "description": "Reusable pipeline templates."},
    {"name": "recommendations", "description": "Rule-based data and pipeline recommendations."},
    {"name": "ensembles", "description": "Blend and stack trained models."},
    {"name": "analyses", "description": "Statistical analyses."},
    {
        "name": "optimization",
        "description": "Hyperparameter optimization studies: random, grid, Bayesian and CMA-ES search, "
        "early stopping, constraints, parallel workers and the ask / report / tell protocol.",
    },
    {"name": "plots", "description": "Model and dataset plots."},
    {"name": "describe", "description": "Available models, metrics and setup parameters."},
    {"name": "experiment-templates", "description": "Saved experiment configurations."},
    {"name": "use-case-templates", "description": "Ready-made use-case templates."},
    {"name": "model-library", "description": "Workspace model allow-list."},
    {"name": "schedules", "description": "Scheduled jobs."},
    {
        "name": "data-refresh",
        "description": "Keep a data source up to date: refresh schedule, version history, column changes.",
    },
    {"name": "webhooks", "description": "Outgoing event webhooks."},
    {"name": "notebooks", "description": "Hosted notebooks and their sessions."},
    {"name": "notebook-servers", "description": "Real Jupyter servers per user on your compute agents: sizes, start, stop, idle shutdown, authenticated proxy."},
    {"name": "notebook-management", "description": "Notebook versions, git sync, parameterised runs (jobs), pipeline step and script export."},
    {"name": "cli-auth", "description": "Sign in the mymlflow command line (device flow)."},
    {"name": "llm", "description": "Advisory AI consultations (never act on their own)."},
    {
        "name": "llm-endpoints",
        "description": "Provider connections, endpoint aliases, prices and usage of LLM endpoints.",
    },
    {
        "name": "llm-gateway",
        "description": "OpenAI-compatible gateway in front of a workspace's LLM endpoints.",
    },
    {
        "name": "queries",
        "description": "SQL editor for analysts: run read-only queries on a connection or an uploaded file, design them visually, browse the schema, and save them with typed parameters and versions.",
    },
    {
        "name": "ask-data",
        "description": "Plain-language questions about a data source, answered by validated query plans.",
    },
    {
        "name": "bi-security",
        "description": "Viewer row security (policies, member attributes, view-as preview) and signed expiring embed tokens with allowed parent origins.",
    },
    {
        "name": "pivot",
        "description": "Pivot tables, segment comparisons, cohort tables and funnels over a dataset, with saved pivots.",
    },
    {
        "name": "science",
        "description": "Science tools (statistics, symbolic maths, solvers, units, design of experiments, molecules, signals, curve fitting, instrument files): bounded runs, history, sweeps on local children or compute agents, reports with LaTeX / MathML export.",
    },
    {
        "name": "requests",
        "description": "Requests to the data-science team: a question with its context (query, pivot, dashboard, dataset), triage, delivery links, comments and an advisory brief draft.",
    },
    {
        "name": "materialize",
        "description": "Keep a saved query or pivot as a versioned dataset, once or on a schedule, with lineage and the source's row security carried over.",
    },
    {
        "name": "llm-extract",
        "description": "Label or extract fields from a text column with the workspace's AI provider: preview, approve, batch run, new dataset version.",
    },
    {
        "name": "finetune",
        "description": "Catalog of open foundation models (license, size, hardware), import into the registry, and fine-tuning jobs (classification, NER, LoRA/QLoRA, provider-hosted) with base-vs-tuned comparison.",
    },
    {
        "name": "knowledge",
        "description": "Workspace knowledge base: add documents, ask questions answered with cited passages.",
    },
    {
        "name": "llm-vs",
        "description": "LLM candidates scored on the same holdout rows as the classic models.",
    },
    {
        "name": "data-doctor",
        "description": "Check a dataset before training: leaks, ID and constant columns, empty cells, "
        "imbalance, duplicates and type problems, each with plain-language fixes.",
    },
    {
        "name": "data-contracts",
        "description": "Check a dataset against a data contract (columns, types, empty cells, ranges, "
        "allowed values, minimum rows, freshness) and get violations with stable codes.",
    },
    {
        "name": "catalog",
        "description": "Trusted-data catalog: owners and stewards, tags, certification and deprecation, column notes and "
        "sensitivity classes, glossary terms, search by column, trust score, freshness and usage of each dataset.",
    },
    {
        "name": "contracts",
        "description": "Stored data contracts: schema, volume bounds and a freshness limit per dataset, checked after "
        "every refresh and on a schedule; a breach becomes a webhook, an email and an activity event.",
    },
    {
        "name": "transforms",
        "description": "SQL models (SELECT statements that read each other, datasets and connection tables), their DAG, "
        "runs, tests, generated docs and date-partition backfills.",
    },
    {
        "name": "text",
        "description": "Text classification on CPU: what the server can do with text columns, "
        "prepare a text column into numbers a model can learn from, and its progress.",
    },
    {
        "name": "data-prep",
        "description": "Combine and reshape datasets with a recipe (join, stack, filter, group, pivot, formulas) into a new derived dataset.",
    },
    {
        "name": "data-scale",
        "description": "Data that does not fit in memory: store a source as partitioned Parquet, "
        "out-of-core statistics, training samples, refit on all rows, and batch scoring in "
        "resumable partitions.",
    },
    {
        "name": "llm-eval",
        "description": "Test sets and evaluation runs for LLM endpoints, live quality monitoring, samples and alerts.",
    },
    {
        "name": "custom-metrics",
        "description": "Custom model metrics defined once (a safe expression, or a Python function that runs only on a compute agent) "
        "and used in AutoML leaderboards, tuning objectives and monitoring.",
    },
    {
        "name": "custom-estimators",
        "description": "Bring your own scikit-learn compatible estimator from a training environment into the AutoML leaderboard; it trains on a compute agent.",
    },
    {
        "name": "neural-networks",
        "description": "Whether neural networks can join an AutoML comparison on this server (deep-learning extras, GPU image).",
    },
    {
        "name": "vision-finetuning",
        "description": "Fine-tune an image classifier or object detector on a compute agent, from base models with checked licences.",
    },
    {
        "name": "bias-mitigation",
        "description": "Apply reweighing or a per-group threshold optimizer to a model and compare fairness before and after.",
    },
    {
        "name": "data-validation",
        "description": "Validation suites for a data source (rules such as not null, unique, range, allowed values, "
        "pattern, row count, freshness, drift against an earlier version), suggested from the data, run on new data, "
        "before training and scoring, and on a schedule. Each stage can warn or block.",
    },
    {
        "name": "data-versions",
        "description": "Immutable versions of a data source with content hash, columns, row count and parent, "
        "and a comparison of two versions (columns, statistics, rows added, removed and changed by key).",
    },
    {
        "name": "lineage-graph",
        "description": "End-to-end lineage from data source to dataset version, recipe, run, model version, "
        "deployment and predictions, and impact analysis: which models are affected if a source changes.",
    },
    {
        "name": "entity-graph",
        "description": "Global search across every kind of entity (data, models, runs, deployments, notebooks, workflows, "
        "prompts, RAG indexes, dashboards, agents), the entity registry, the lineage of one entity (what it came from, "
        "what depends on it) and links added by hand between entities.",
    },
    {
        "name": "data-import",
        "description": "Datasets from a public link, the sample gallery or a synthetic copy.",
    },
    {
        "name": "customers",
        "description": "Customer analytics from an orders table: key numbers, RFM segments, ABC, "
        "cohorts, an overdue watch list, and ready churn / value prediction tables.",
    },
    {
        "name": "tracking",
        "description": "Log runs from your own code (params, metrics over steps, files, "
        "ONNX models) with an API key of scope `track`; they show next to the AutoML runs.",
    },
    {
        "name": "tracking-reports",
        "description": "Shareable reports of tracked runs: text with live charts and tables, "
        "saved as versions and exported as a self-contained HTML or PDF file.",
    },
    {
        "name": "tracking-boards",
        "description": "Saved dashboards of panels (charts over the runs and metrics of a project) and "
        "threshold alerts on run metrics with email, Slack and webhook delivery.",
    },
    {
        "name": "tracking-compat",
        "description": "Compatible with clients that speak the MLflow REST protocol. Covers "
        "experiments (create, search, rename, delete, restore, tags), runs (log, search, nested, "
        "delete, restore, inputs, notes), metric history (paged and sampled), the artifact "
        "service (/api/2.0/mlflow-artifacts) and logged models, under /api/2.0/mlflow. "
        "Compatibility is descriptive: this is not an MLflow server.",
    },
    {
        "name": "genai-compat",
        "description": "Traces for clients that speak the MLflow REST protocol (/api/3.0/mlflow and "
        "/api/2.0/mlflow: start, search, tags, assessments, delete; trace data as traces.json) and "
        "OpenTelemetry OTLP at /v1/traces. Prompts use the registered-model routes of tracking-compat.",
    },
    {
        "name": "tracking-import",
        "description": "Bring runs in from a server that speaks the MLflow REST protocol, or from "
        "W&B export files (runs CSV and history JSON). Imports run as background jobs; a token "
        "is used for the job only and never stored.",
    },
    {
        "name": "model-uploads",
        "description": "Import models trained elsewhere (ONNX, scikit-learn pickle / joblib, XGBoost, "
        "LightGBM, CatBoost): checked in an isolated sandbox, registered as model versions and "
        "deployed like any other. Pickle files run code, so they need a workspace admin.",
    },
    {"name": "comments", "description": "Comments on experiments, runs and pipelines."},
    {"name": "governance", "description": "Approval workflows."},
    {"name": "git", "description": "Git repository integration."},
    {"name": "billing", "description": "Evaluation limits and usage (no plans: every feature, clear volume caps)."},
    {"name": "audit-logs", "description": "Audit trail of changes."},
    {"name": "Public", "description": "Unauthenticated endpoints used by the marketing site."},
    {
        "name": "Sharing",
        "description": "Public read-only links to a run's results: create, list, turn off.",
    },
    {
        "name": "Public forms",
        "description": "A public prediction form for a deployment: create, rename or hide fields, rotate or delete the link, and the unauthenticated answer routes.",
    },
    {
        "name": "agency",
        "description": "Agency mode: clients, white-label logo and colour, read-only client view links and per-client usage for billing.",
    },
    {
        "name": "Academy",
        "description": "Learner accounts, course progress, exams and certificates for learning.mymlflow.com (separate from app users).",
    },
    {
        "name": "drivers",
        "description": "Why did a number change between two periods or groups (key drivers), and saved summaries that refresh and are mailed on a timetable.",
    },
    {
        "name": "metrics",
        "description": "Governed metric definitions (net sales, orders, average order value): one agreed formula that Ask your data and the key drivers use. Drafts are approved by a workspace owner or admin; editing an approved metric makes a new version.",
    },
    {
        "name": "semantic-models",
        "description": "Semantic models: entities over data sources, relationships, measures with time helpers (previous period, year to date, rolling) and hierarchies, queried through one small JSON spec. A measure can use an approved governed metric.",
    },
    {
        "name": "dashboards",
        "description": "Dashboards: versioned documents of panels (KPI, table, bar, line, pie, text) over governed metrics or saved Ask-your-data queries, with global date and category filters computed on the server, and read-only share links that freeze a snapshot.",
    },
    {
        "name": "resource-access",
        "description": "Access groups and the access list of one dashboard, saved query, pivot, semantic model, agent, workflow, notebook or dataset: owner, editors and viewers (people or groups), restricted or workspace-wide visibility, and a who-has-access report. A grant never gives more than the member's workspace role; every change is audited.",
    },
    {
        "name": "prediction-sink",
        "description": "Predictions and model health as data: a deployment's batch, scheduled and sampled online predictions kept as an append-only table that is also a data source (SQL editor, dashboards, reports, Ask your data), a daily model-health table, and write-back to Postgres, MySQL, SQL Server, Snowflake or BigQuery (insert or merge on keys, opt-in per connection).",
    },
    {"name": "setup", "description": "First-run setup of a self-hosted install."},
    {"name": "admin", "description": "Installation administration (admin scope)."},
    {"name": "admin-backup", "description": "Backup and restore (admin scope)."},
    {"name": "admin-queues", "description": "Queues and workers (admin scope)."},
    {"name": "meta", "description": "Health and version."},
    {
        "name": "labeling",
        "description": "Data labeling: projects over a dataset version, annotators and reviewers, queue, agreement metrics, pre-labels, active learning, export as a new dataset version.",
    },
    {"name": "feature-store", "description": "Feature store: reusable feature views over your data sources, versioned; point-in-time training sets without leakage; an online store (database or Redis) refreshed on a schedule or by streaming ingestion and read by deployments, request-time transforms, warehouse point-in-time joins, with statistics, drift and lineage."},
    {
        "name": "genai",
        "description": "GenAI ops: prompt registry (immutable versions, aliases, diff, lineage), "
        "LLM traces received over OpenTelemetry OTLP/HTTP and from the platform's own AI calls, "
        "human feedback, LLM judges on traces, exports and test sets built from traces.",
    },
    {"name": "deploy-targets", "description": "Deploy where the customer runs: connect Kubernetes (plain or KServe), AWS SageMaker, Azure ML, Google Vertex AI or Cloud Run, apply the deployment kit or a vLLM model, sync status, move traffic between revisions (canary, blue/green), roll back, set autoscaling and GPU pools, and export quantized ONNX bundles for the edge."},
    {
        "name": "rag-pipelines",
        "description": "RAG pipeline builder: chunking and embedding policies, a vector index (pgvector when PostgreSQL has it, else hnswlib or an exact scan), retrieval evaluation (recall@k, MRR, nDCG, judged groundedness) and deployment of a pipeline as a model on the LLM gateway.",
    },
    {
        "name": "rag-sources",
        "description": "Document sources of a RAG pipeline: object-storage prefixes (S3, GCS, Azure Blob), web crawls that honour robots.txt, sitemaps and generic REST APIs, synced on a schedule and incrementally (only changed documents are read and re-embedded), with metadata filters, reranking and advisory query rewriting on retrieval.",
    },
    {
        "name": "llm-optimizer",
        "description": "Cheaper gateway calls: a per-endpoint exact and semantic answer cache (opt-in, PII-free keys, capped), cheap-first routing with escalation to the endpoint's own model, and the cost dashboard (spend, cache and routing savings, fallbacks) per day, endpoint and model.",
    },
    {
        "name": "guardrails",
        "description": "Per-endpoint guardrails of the LLM gateway: PII, toxicity and jailbreak checks on requests, PII, toxicity and JSON-schema checks on answers, with flag, mask or block actions, an optional judge for borderline texts and a metadata-only event log.",
    },
    {
        "name": "agent-evaluation",
        "description": "Conversation and agent evaluation: multi-turn judges over sessions, tool-call metrics, simulated users, and a playground that runs registry prompt versions against gateway endpoints and links back to traces.",
    },
    {"name": "fleet-ops", "description": "The fleet of endpoints on one screen (health, SLO error budgets, drift, cost, owner), batch rollback / scale / pause with approval, the platform autoscaler of pool-hosted runtimes, pod logs, on-call runbooks and the text / embedding drift view."},
    {"name": "serving", "description": "Run deployments on dedicated serving runtimes with replicas and autoscaling, roll out new models by canary or blue/green with automatic rollback, set latency SLOs, load test, and predict asynchronously or from Redis Streams and Kafka."},
    {"name": "model-monitoring", "description": "Monitoring of a deployment by hour, day or week: prediction drift, input drift, data quality, performance once the real answers arrive, custom metrics, alert rules and retraining hooks."},
    {"name": "explanations", "description": "Why a deployed model gave an answer: per-input contributions on demand and for a sample of production rows."},
    {"name": "responsible-ai", "description": "Responsible AI for a trained model: explanations, partial dependence, error analysis, counterfactual examples, data balance and a scorecard PDF."},
    {
        "name": "orchestration",
        "description": "DAG pipelines of steps (load, validate, train, evaluate, register, approve, deploy): "
        "versioned definitions, runs with per-step status and logs, triggers (schedule, new data, drift, webhook, git push) and exports.",
    },
]

_ERROR_SCHEMA: dict[str, Any] = {
    "title": "Error",
    "type": "object",
    "required": ["detail"],
    "properties": {
        "detail": {
            "description": "What went wrong: a message, or a list of validation errors.",
            "anyOf": [
                {"type": "string"},
                {"type": "array", "items": {"$ref": "#/components/schemas/ValidationError"}},
                {
                    "type": "object",
                    "required": ["code", "message"],
                    "properties": {"code": {"type": "string"}, "message": {"type": "string"}},
                },
            ],
        }
    },
    "example": {"detail": "this API key lacks the required scope ('write')"},
}

_VALIDATION_ERROR_SCHEMA: dict[str, Any] = {
    "title": "ValidationError",
    "type": "object",
    "required": ["loc", "msg", "type"],
    "properties": {
        "loc": {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "integer"}]}},
        "msg": {"type": "string"},
        "type": {"type": "string"},
    },
}

_RATE_HEADERS: dict[str, Any] = {
    "X-RateLimit-Limit": {
        "description": "Requests allowed per window for this API key.",
        "schema": {"type": "integer"},
    },
    "X-RateLimit-Remaining": {
        "description": "Requests left in the current window.",
        "schema": {"type": "integer"},
    },
    "X-RateLimit-Reset": {
        "description": "Seconds until a request slot frees up.",
        "schema": {"type": "integer"},
    },
}


def _error(description: str, **extra: Any) -> dict[str, Any]:
    return {
        "description": description,
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
        **extra,
    }


_STANDARD_ERRORS: dict[str, dict[str, Any]] = {
    "401": _error("Missing, invalid, expired or revoked credential."),
    "403": _error("Valid credential without the required scope or role."),
    "404": _error("Not found, or not visible to the caller."),
    "429": _error(
        "Rate limit exceeded.",
        headers={
            "Retry-After": {"description": "Seconds to wait.", "schema": {"type": "integer"}},
            **_RATE_HEADERS,
        },
    ),
}

_IDEMPOTENCY_PARAM_DESCRIPTION = (
    "Unique key (e.g. a UUID) that makes retries safe: a repeat within 24 h "
    "returns the resource the first call created instead of creating another."
)

# (method, path) -> {"request": example, "response": example, "status": code}
_EXAMPLES: dict[tuple[str, str], dict[str, Any]] = {
    ("post", "/api/v1/experiments/{experiment_id}/runs"): {
        "request": {
            "plan": "compare",
            "data_source_id": "0b6d8f0e-2c1a-4d1e-9a51-3f2a7f1c9e10",
            "target": "churned",
            "plan_params": {"n_select": 3},
        },
        "response": {
            "id": "7f3c1d2e-9b8a-4c6d-8e5f-1a2b3c4d5e6f",
            "experiment_id": "c2a4e6f8-1b3d-4f5a-8c7e-9d0b1a2c3e4f",
            "status": "queued",
        },
        "status": "202",
    },
    ("get", "/api/v1/runs/{run_id}/trials"): {
        "description": "The leaderboard: trials sorted by `rank` (best first) once the run ends.",
        "response": {
            "run_id": "7f3c1d2e-9b8a-4c6d-8e5f-1a2b3c4d5e6f",
            "items": [
                {
                    "id": "a1b2c3d4-0000-4000-8000-000000000001",
                    "model_id": "lightgbm",
                    "name": "Light Gradient Boosting Machine",
                    "rank": 1,
                    "is_best": True,
                    "status": "succeeded",
                    "metrics": {"AUC": 0.912, "Accuracy": 0.874, "F1": 0.701},
                },
                {
                    "id": "a1b2c3d4-0000-4000-8000-000000000002",
                    "model_id": "lr",
                    "name": "Logistic Regression",
                    "rank": 2,
                    "is_best": False,
                    "status": "succeeded",
                    "metrics": {"AUC": 0.887, "Accuracy": 0.861, "F1": 0.664},
                },
            ],
        },
        "status": "200",
    },
    ("post", "/api/v1/deployments/{endpoint_slug}/predict"): {
        "request": {"rows": [{"tenure": 12, "plan": "pro", "monthly_spend": 49.0}]},
        "response": {
            "deployment_id": "5e6f7a8b-1c2d-4e3f-9a0b-1c2d3e4f5a6b",
            "endpoint_slug": "churn-prod",
            "predictions": [{"index": 0, "prediction": 1, "probabilities": {"0": 0.17, "1": 0.83}}],
            "latency_ms": 14.2,
            "request_id": "f0e1d2c3-b4a5-4697-8877-665544332211",
        },
        "status": "200",
    },
    ("post", "/api/v1/workspaces/{workspace_id}/data-sources/upload"): {
        "description": (
            "Multipart form: `file` (the CSV), `name` and optional `description`.\n\n"
            "```bash\ncurl -X POST $BASE/api/v1/workspaces/$WS/data-sources/upload \\\n"
            f'  -H "{API_KEY_HEADER}: $MLFLOW_API_KEY" \\\n'
            '  -F file=@churn.csv -F name="Churn 2026"\n```'
        ),
        "response": {
            "id": "0b6d8f0e-2c1a-4d1e-9a51-3f2a7f1c9e10",
            "workspace_id": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
            "name": "Churn 2026",
            "kind": "csv_upload",
            "description": None,
        },
        "status": "201",
    },
}

_IDEMPOTENT_OPERATIONS = {
    ("post", "/api/v1/experiments/{experiment_id}/runs"),
    ("post", "/api/v1/deployments/{deployment_ref}/batch"),
}


def _secured(op: dict[str, Any]) -> bool:
    return any("BearerAuth" in req or "ApiKeyAuth" in req for req in op.get("security", []) or [])


def _decorate(schema: dict[str, Any]) -> dict[str, Any]:
    components = schema.setdefault("components", {})
    schemas = components.setdefault("schemas", {})
    schemas["Error"] = _ERROR_SCHEMA
    schemas.setdefault("ValidationError", _VALIDATION_ERROR_SCHEMA)
    if "HTTPValidationError" in schemas:
        schemas["HTTPValidationError"] = {"$ref": "#/components/schemas/Error"}

    for path, item in schema.get("paths", {}).items():
        for method, op in item.items():
            if not isinstance(op, dict):
                continue
            responses = op.setdefault("responses", {})
            if "422" in responses:
                responses["422"] = _error("Request validation failed.")
            if _secured(op):
                # Only the current names: the legacy header is documented in
                # the components (and accepted), not offered per operation.
                anonymous_ok = {} in (op.get("security") or [])
                op["security"] = [{"ApiKeyAuth": []}, {"BearerAuth": []}]
                if anonymous_ok:  # public deployments: no credential needed
                    op["security"].append({})
                for code, resp in _STANDARD_ERRORS.items():
                    responses.setdefault(code, resp)
                for code, resp in responses.items():
                    if code.startswith("2"):
                        resp.setdefault("headers", {}).update(_RATE_HEADERS)
            example = _EXAMPLES.get((method, path))
            if example:
                if "description" in example:
                    op["description"] = (
                        op.get("description", "") + "\n\n" + example["description"]
                    ).strip()
                if "request" in example:
                    body = op.get("requestBody", {}).get("content", {}).get("application/json")
                    if body is not None:
                        body["example"] = example["request"]
                resp = responses.setdefault(example["status"], {"description": "Success"})
                content = resp.setdefault("content", {}).setdefault("application/json", {})
                content["example"] = example["response"]
            if (method, path) in _IDEMPOTENT_OPERATIONS:
                for param in op.get("parameters", []):
                    if param.get("name") == "Idempotency-Key":
                        param["description"] = _IDEMPOTENCY_PARAM_DESCRIPTION
    return schema


def install_openapi(app: FastAPI) -> None:
    """Replace ``app.openapi`` with the decorated schema and add the docs routes."""

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(
                title=API_TITLE,
                version=app.version,
                description=API_DESCRIPTION,
                routes=app.routes,
                tags=TAGS,
                servers=[{"url": "/", "description": "This server"}],
            )
            app.openapi_schema = _decorate(schema)
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]

    def _swagger() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url=OPENAPI_URL, title=f"{API_TITLE} - docs")

    def _redoc() -> HTMLResponse:
        return get_redoc_html(openapi_url=OPENAPI_URL, title=f"{API_TITLE} - reference")

    def _spec() -> JSONResponse:
        return JSONResponse(app.openapi())

    for path, endpoint in (
        (OPENAPI_URL, _spec),
        ("/openapi.json", _spec),
        (DOCS_URL, _swagger),
        ("/docs", _swagger),
        (REDOC_URL, _redoc),
        ("/redoc", _redoc),
    ):
        app.add_api_route(path, endpoint, methods=["GET"], include_in_schema=False)
