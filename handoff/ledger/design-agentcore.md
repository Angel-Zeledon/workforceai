# Design: agent core (`agent_runtime/`), wave AGENTS

Branch `feat/studio-v2-agentcore` (from `feat/studio-v2-enterprise`). Clean-room: behaviours and patterns
from `handoff/research/agents-bi-2026-12-13/agents-orchestration.md`, no code or text from any product.
Name: the package is `pycaret_server/agent_runtime/` and the routes live under `/workspaces/{ws}/agents`.
`pycaret_server/agents/` is the COMPUTE agent package (train jobs) and is not touched.

Principle (repo rule): the model proposes, a human approves, deterministic code executes. The model never
runs anything: it returns one JSON decision per step; our policy layer judges it; our handler runs it.

## 1. Pieces

| Piece | Module | What it does |
|---|---|---|
| AgentSpec | `spec.py` | JSON, validated and normalised: name, instructions, model, tools, limits, approval policy, deny list, optional output schema, optional MCP server declarations. Hash-stable. |
| Versions | `models.py` | `agentrt_agents` (mutable metadata) + `agentrt_versions` (immutable spec per version; no update, no delete). A run pins one version. |
| Tool registry | `tools.py` | `Tool(name, description, input_schema, output_schema, risk, handler, scope_check, replay_safe)`. Built-ins call the platform through its own REST routes as the run's initiator. |
| Platform client | `platform.py` | In-process ASGI call with a short-lived token of the initiator: the authz is the REST authz (same as the MCP server does). |
| Policy | `policy.py` | Deterministic, before every tool call: allow list, deny globs, schema validation, workspace scope check, call and write-call caps, risk-class approval. Returns allow / approve / deny + coded reason. |
| Model port | `model_port.py` | One protocol `decide(...)`. Backends: workspace LLM provider via `LLMRouter` (no vendor SDK import here) or an endpoint alias through `llm_endpoints.internal.chat_once` (gateway budget/rate/egress). Tests inject a scripted fake. |
| Executor | `executor.py` | Durable loop plan -> tool -> observe. Every step is a committed row before and after its effect. Lease + heartbeat on the run; stale lease = resumable. |
| Approvals | `approvals.py` | `agentrt_approvals`; approvers = `model_approvals.approver_ids` (admins + designated), nobody signs their own run unless nobody else could; decision is idempotent; approve re-queues the run. |
| Trace | `tracing.py` | Each step row is a span (trace_id, span_id, parent_span_id, kind, input hash, tool, latency, tokens, cost, status). Seam: `register_trace_sink(fn)` + `run_spans()` in an OTLP-like dict shape. No dependency on genai. |
| Dispatch | `dispatch.py` | `Job(kind="agent_run")` on the existing queue (Redis list when `runs_backend=redis`, thread pool otherwise); worker handler registered in `worker.py`. Stale sweeper job in the scheduler. |
| Limits | `limits.py` | PlanLimits `max_agents`, `max_agent_runs_per_day`, `max_agent_steps` (evaluation account only; absent = unlimited). |
| API | `api/agent_runtime.py` | CRUD, versions, runs, approve/reject/cancel/resume, steps, trace, SSE-less polling with `?after_seq=`, approval inbox, tool catalog. |

## 2. Data model (migration `d3a7c1e5b9f2`, down_revision `a8c2e4f6b1d3`)

- `agentrt_agents`: id, workspace_id, name (unique per workspace), description, status `active|archived`,
  latest_version, created_by, timestamps.
- `agentrt_versions`: id, agent_id, version, spec JSON, spec_hash, note, created_by, created_at. unique(agent_id, version).
- `agentrt_runs`: id, workspace_id, agent_id, version_id, version, status
  `queued|running|waiting_approval|succeeded|failed|cancelled`, input JSON, output JSON, error_code, error_params,
  initiated_by, trigger JSON, trace_id, parent_run_id, depth, steps, tool_calls, write_calls, tokens_in, tokens_out,
  cost_micro, cancel_requested, lease_owner, lease_until, job_id, deadline_at, started_at, finished_at, timestamps.
- `agentrt_steps` (span rows): id, run_id, seq, kind `llm|tool`, status, tool, risk, idem_key, input JSON,
  input_hash, output JSON, error_code, trace_id, span_id, parent_span_id, started_at, ended_at, latency_ms,
  tokens_in, tokens_out, cost_micro. unique(run_id, seq), unique(run_id, idem_key).
- `agentrt_approvals`: id, workspace_id, run_id, step_id, tool, risk, arguments JSON, summary, state
  `pending|approved|rejected|cancelled`, requested_by, decided_by, decided_at, decision_reason, timestamps.

## 3. Executor contract

1. Claim by compare-and-set on `status` + `lease_until` (queued, or running with an expired lease).
2. Loop: cancel flag -> caps (steps, depth, tokens, cost USD, timeout, tool calls) -> resolve the last open tool
   step, else ask the model for one decision -> write the `llm` step (committed) -> if `tool`: write a `tool` step
   `planned` with idempotency key `sha256(run_id:seq)` (deterministic, so identical after a restart) -> policy ->
   `awaiting_approval` | `denied` | `running` -> run handler -> `ok|error` (committed) -> next.
3. Restart rules for a tool step found `running`: `read` tools and `replay_safe` tools run again with the SAME key
   (REST built-ins send it as `Idempotency-Key`, so the platform dedups); any other write is NOT repeated: the run
   fails with `agent_tool_outcome_unknown` for a human to look at.
4. Approval: the step becomes `awaiting_approval`, an approval row is created, the run goes `waiting_approval`,
   the worker returns. Approve -> step `approved`, run `queued`, new job; reject -> step `rejected`, the model sees the
   rejection and may continue. Repeating the same decision is a no-op.
5. Stop reasons are coded (`agent_limit_steps`, `agent_limit_tokens`, `agent_limit_cost`, `agent_limit_timeout`,
   `agent_limit_depth`, `agent_limit_tool_calls`, `agent_cancelled`...), stored on the run, translated en+es.
6. Tool output is untrusted text: size-capped, handed to the model inside a labelled data fence, never executed.

## 4. Risk classes and approval

`read` auto by default. `write` needs approval by default. `destructive` can never be `auto` (spec validation refuses
it): approval or deny only. A spec may loosen `write` to `auto` (an explicit, versioned choice). MCP tools declared in
a spec carry their own risk class; remote descriptions are never trusted. Egress: URL must pass
`security.egress.check_url` (SSRF guard) AND match `PYCARET_AGENT_MCP_ALLOWED_HOSTS` (empty = no external MCP).

## 5. Identity (decision for the owner)

Tools run as the run's initiator (the user who started it, or the user a trigger is bound to), with a 5-minute token:
the run can never do more than that person, and the audit log shows who. The research recommended a separate agent
identity with its own scope; the seam is `platform.PlatformClient.token_for(run)` - swap it to mint an agent key.

## 6. Seams

- Tracing: `tracing.register_trace_sink`, `tracing.run_spans`, `GET .../runs/{id}/trace`.
- Triggers: `dispatch.start_run(..., trigger={"kind": "manual|api|event|schedule", ...})`; cron/event hooks call it later.
- Multi-agent: `agent.call` tool (write class), child run executed inline, `parent_run_id`, `depth` capped by `max_depth`.
- Publish as endpoint / MCP tool: versions are immutable and addressable, nothing else needed.

## 7. Not in this wave

Triggers (cron/event/webhook), memory, guardrail packs (PII masking on input/output), eval-on-publish, endpoint
publishing, remote MCP authentication, visual graph editor, A2A.
