# Design: GenAI ops — prompt registry, LLM tracing, evaluation on traces (genaiops, WAVE11)

Branch feat/studio-v2-genaiops (from int20 dc771df7). Worktree .worktrees/sv2-genaiops.
Parity target (research rows competitors-a/b, "LLMOps / GenAI"): MLflow 3 GenAI (tracing OTel-compatible,
prompt registry with immutable versions/aliases/diff, LLM judges, gateway), W&B Weave (traces, evals,
prompts, cost), Comet Opik (tracing with token cost, judges, test suites from traces, prompt mgmt),
Vertex GenAI eval (datasets from production logs, eval of agents with traces). Own implementation only.

## What exists (found, extended — not rebuilt)
- `llm_endpoints/` = an **AI gateway already**: per-workspace providers + endpoint aliases with primary +
  fallback, monthly USD budgets (reserve/settle), per-endpoint rate limit, concurrency caps, egress guard,
  metadata-only usage log (`llm_usage`), prices table. => item (4) is EXTEND, not build: the gateway joins a
  caller's trace when the call carries a W3C `traceparent` header (one `llm` span with model, tokens, cost,
  latency, fallback flag; never the prompt/answer, keeping the gateway's privacy promise).
- `llm_eval/` = test sets, runs (candidates = endpoint + system prompt), checks, LLM judge (`judge.py`,
  strict JSON verdict), monitoring + samples + alerts. Extended: a candidate may reference a registered
  prompt (`prompt: "name@3" | "name:production" | "name"`), which records lineage; a dataset (test set)
  can be built from traces; the same judge scores stored trace answers (judge jobs).
- `llm/router.py` (`LLMRouter.consult`) = every advisory/copilot/ask-data/RAG model call of the platform.
  Extended: each consult is recorded as a platform trace (`source=platform`) or as a child `llm` span of
  the active platform trace; RAG ("Ask your documents") records a `chain` trace with a `retrieval` span.
- Nothing existed for prompt registry, traces, spans, OTLP, human feedback on LLM outputs.

## Licensing / dependencies
No new dependency at all. OTLP/HTTP is implemented by hand: JSON encoding (`application/json`) AND the
protobuf encoding (`application/x-protobuf`) via a ~150-line wire-format decoder written from the public
OTLP field numbers (no `opentelemetry-proto`, no `protobuf`). gzip via stdlib. Diff via stdlib `difflib`.
No `mlflow` package, no copied code/text/UI.

## Data model (migration `a4d9e2c7f1b8`, down_revision `f1a3c5e7b9d2`, reversible, SQLite + Postgres)
- `genai_prompts` (workspace_id, name slug unique per ws, description, tags JSON, latest_version, created_by)
- `genai_prompt_versions` (prompt_id, version int unique per prompt, kind `text|chat`, template Text,
  messages JSON (chat), variables JSON, model_settings JSON, commit_message, content_hash, created_by).
  Immutable: no update/delete route. Identical content to the latest version -> 409 `genai_prompt_unchanged`.
- `genai_prompt_aliases` (prompt_id, alias unique per prompt, version_id, updated_by). `latest` is reserved
  (always the newest version).
- `genai_prompt_links` (lineage: prompt_id, version_id, kind `eval_run|app|endpoint`, ref, label,
  last_seen_at; unique version+kind+ref). Filled automatically: eval run candidates that use a prompt,
  `app` = service name of traces whose spans used the version (or `?app=` on load), `endpoint` = gateway
  endpoint seen in those traces.
- `genai_traces` (workspace_id, trace_id hex32 unique per ws, name, source `otlp|sdk|platform|gateway`,
  service, status `ok|error|unset`, started_at, ended_at, duration_ms, span_count, error_count, tokens_in,
  tokens_out, cost_micro, input_preview, output_preview, session_id, user_label, tags JSON, thumbs_up,
  thumbs_down, judge_score (latest mean), created_at, expires_at)
- `genai_spans` (trace_pk, span_id hex16 unique per trace, parent_span_id, name, kind
  `llm|retrieval|tool|chain|agent|embedding|other`, status, status_message, start_ns, end_ns, model,
  tokens_in, tokens_out, cost_micro, input Text, output Text, attributes JSON, events JSON,
  prompt_version_id FK SET NULL)
- `genai_feedback` (trace_pk, workspace_id, span_id, source `human|judge`, thumb -1/+1, label, comment,
  expected, score 0..1, reason, judge_job_id, created_by)
- `genai_judge_jobs` (workspace_id, status queued|running|succeeded|partial|failed|cancelled, config JSON
  {endpoint, rubric, name, pass_score}, trace_ids JSON, total, done, failed, budget_micro, spent_micro,
  error_code, created_by, started_at, finished_at)

## Span mapping (OTLP -> our span)
kind from `openinference.span.kind` (LLM, RETRIEVER, TOOL, CHAIN, AGENT, EMBEDDING, RERANKER) or
`gen_ai.operation.name` (chat/text_completion/generate_content -> llm, embeddings -> embedding,
execute_tool -> tool, invoke_agent/create_agent -> agent) or our own `mymlflow.span.kind`; else other.
model: `gen_ai.response.model` / `gen_ai.request.model` / `llm.model_name`. tokens: `gen_ai.usage.input_tokens|
output_tokens` (also legacy prompt/completion names, `llm.token_count.prompt|completion`). input/output:
`input.value`/`output.value`, `gen_ai.prompt`/`gen_ai.completion`, `mymlflow.input`/`mymlflow.output`,
or the gen_ai.*.message events. Cost = tokens x price (workspace price table, built-in prices; unknown
model = 0, flagged `cost_estimated=false`) unless the span sends `mymlflow.cost_usd`/`gen_ai.usage.cost`.
Prompt link: `mymlflow.prompt` = `name@version` (or `mymlflow.prompt.name` + `.version`).
Session/user: `session.id`, `user.id`/`enduser.id`. Tags: `mymlflow.tag.<k>`.
Error status: OTLP status code 2, or an `exception` event.
Caps: input/output 16 000 chars each (redaction not applied: these are the app owner's own data;
documented), 64 attributes / 8 KB JSON per span, 20 events, 1 000 spans per trace, 2 000 spans and 5 MB per
request.

## REST (prefix /api/v1, new tag `genai` "Prompt registry, LLM traces, feedback and judges on traces")
Roles: viewers read; workspace writers (not read-only roles) create/feedback/judge; demo accounts blocked
from writes (`genai_demo_blocked`). Kill switch `PYCARET_GENAI_ENABLED` (default true) -> 404 `genai_disabled`.

Prompts
| GET  /workspaces/{ws}/genai/prompts?q= | list: {id,name,description,tags,latest_version,aliases:{alias:version},updated_at} |
| POST /workspaces/{ws}/genai/prompts | {name, description?, tags?, kind?, template?|messages?, model_settings?, commit_message?} -> 201 prompt detail (version 1) |
| GET  /genai/prompts/{id} | prompt + versions [{version,commit_message,created_at,created_by_name,aliases,variables}] + aliases |
| PATCH /genai/prompts/{id} | {description?, tags?} |
| DELETE /genai/prompts/{id} | 204 |
| POST /genai/prompts/{id}/versions | {kind?, template?|messages?, model_settings?, commit_message?} -> 201 version |
| GET  /genai/prompts/{id}/versions/{version} | full version: template, messages, variables, model_settings, commit_message, aliases |
| PUT  /genai/prompts/{id}/aliases/{alias} | {version} -> aliases |
| DELETE /genai/prompts/{id}/aliases/{alias} | 204 |
| GET  /genai/prompts/{id}/diff?from=&to= | {from,to,kind_changed,lines:[{op:"equal"|"add"|"remove",text}],variables_added,variables_removed,model_settings_changes:[{key,before,after}],commit_message} |
| GET  /genai/prompts/{id}/lineage | {items:[{kind,ref,label,version,last_seen_at}]} |
| POST /genai/prompts/{id}/render | {version?|alias?, variables} -> {text?|messages?, missing:[]} (read scope) |
| GET  /workspaces/{ws}/genai/prompts/by-name/{name}?alias=&version=&app= | load for code: full version + `prompt_name`, `uri` ("name@3") |

Traces
| POST /api/v1/tracking/otlp/v1/traces | OTLP/HTTP receiver (JSON or protobuf, gzip ok). Key scope `track` (write implies), `Authorization: Bearer pck_` accepted. Workspace = key binding or `X-Workspace-Id`. Answer = OTLP ExportTraceServiceResponse (partial success lists rejected spans + reason, e.g. daily cap). |
| GET  /workspaces/{ws}/genai/traces | filters q (name/preview/trace id), status, source, service, kind (has span kind), prompt (version id), feedback=up|down|any|none, session, from, to, min_ms, offset, limit<=100 -> {items,total,offset,limit} |
| GET  /genai/traces/{id} | trace + spans (ordered by start) + feedback |
| DELETE /genai/traces/{id} | 204 (writer) |
| GET  /workspaces/{ws}/genai/traces-stats?days=7 | per day: traces, errors, p50/p95 ms, tokens, cost, thumbs |
| GET  /workspaces/{ws}/genai/traces-export?format=jsonl|csv&<filters> | download (max 5 000) incl. feedback |
| POST /genai/traces/{id}/feedback | {thumb?, label?, comment?, expected?, span_id?} -> 201 |
| DELETE /genai/feedback/{id} | author or admin |
| POST /workspaces/{ws}/genai/traces-to-eval-set | {trace_ids, set_id?|name?, expected:"feedback"|"output"|"none"} -> {set_id, added, skipped} |
| POST /workspaces/{ws}/genai/judge-jobs | {trace_ids<=50, endpoint, rubric, name?, pass_score?, budget_usd?} -> 202 job |
| GET  /workspaces/{ws}/genai/judge-jobs, GET /genai/judge-jobs/{id}, POST /genai/judge-jobs/{id}/cancel |
| GET  /workspaces/{ws}/genai/config | caps, retention days, traces today / per-day cap, OTLP path, platform tracing on |

Judge jobs reuse `llm_eval.judge` (same rubric prompt, strict JSON) and `llm_endpoints.internal.chat_once`
(gateway budgets/caps/usage apply); each verdict is a `genai_feedback` row `source=judge`.

## Platform tracing
`genai/tracer.py`: `platform_trace(workspace_id, name, kind)` context manager (contextvar holds the open
trace) + `record_llm_call(...)` used by `LLMRouter.consult`: inside an open platform trace it adds a child
`llm` span, otherwise it writes a one-span trace. Redacted consultations (ask data, documents) store no
input/output, only name/model/latency/status. RAG: `chain` trace "Ask your documents" with a `retrieval`
span (question, passage ids, scores) and the `llm` span. Never breaks the feature (all errors swallowed,
own DB session). Switch `PYCARET_GENAI_TRACE_PLATFORM` (default true). Counts against the daily cap.

## Limits (evaluation account: added to PlanLimits)
`max_traces_per_day` (evaluation 1 000/workspace/UTC day; new traces beyond it are rejected, spans of an
already accepted trace still land) and `max_trace_retention_days` (evaluation 14; self-hosted setting
`genai_trace_retention_days` 30). Usage page item `traces` (period day). Prompts: 200 per workspace,
500 versions per prompt, template 20 000 chars. Judge: 50 traces per job, 1 active job per workspace, budget
cap like evaluation runs. Rate limits per user: ingest 600/min, judge starts 10/min, export 20/min.
Purge of expired traces runs in the LLM maintenance tick (and works without LLM endpoints enabled via
its own scheduler hook in that tick).

## Code surfaces
SDK (`packages/sdk-python/mlflow_es`): `client.prompts` (list/get/create/create_version/set_alias/
delete_alias/diff/load(name, alias=, version=)) returning `PromptVersion.format(**vars)`; tracing
`client.tracer(service=...)` -> `@tracer.trace(kind=...)` decorator and `with tracer.span(name, kind)`
context manager, `span.set_inputs/set_outputs/set_tokens/set_prompt(pv)/traceparent()`; export OTLP/JSON
batch on root end (best effort, never raises into the app). MCP read tools: list_prompts, get_prompt,
list_traces, get_trace. UI: Models page gets two tabs, **Prompts** and **Traces** (list + detail:
versions, diff, aliases, lineage; explorer with filters/search, tree + timeline, span detail, feedback,
judge, add to test set, export). Docs en+es: `api/prompts.mdx`, `api/llm-tracing.mdx`.

## Not in this round (open)
- Online (automatic) judges on sampled live traces; multi-turn conversation simulation; prompt optimizer.
- OTLP metrics/logs; gRPC transport (HTTP only).
- Linking prompts to gateway endpoints as a managed system prompt (lineage only, from traces).
- Redaction of trace payloads (owner's own app data; a switch could be added).
