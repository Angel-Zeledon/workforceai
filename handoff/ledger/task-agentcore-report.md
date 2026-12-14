# Task agentcore report (2026-12-13)

Branch `feat/studio-v2-agentcore`, worktree `.worktrees/sv2-agentcore`. HEAD 959fd65a3 + this report. No push, no merge.
First step done: `git merge --no-ff feat/studio-v2-int21` (6eb2f222f). One conflict in `serving.py`, resolved keeping both sides: the enterprise integrity check, then int21's `_loads` (joblib fallback).

## Built (first coherent slice of design-agentcore.md)

- **`pycaret_server/agent_runtime/`**
  - `spec.py`: the AgentSpec. Normalised, hash-stable, coded `agent_spec_invalid` naming the field.
    It holds instructions, `tools`, limits, the approval policy, deny globs and an optional output schema.
    A destructive tool can never be set to `auto`.
  - `models.py` and migration `d3a7c1e5b9f2` (down_revision `a8c2e4f6b1d3`): `agentrt_agents`, `agentrt_versions` (immutable), `agentrt_runs`, `agentrt_steps` (each step is also a span) and `agentrt_approvals`.
  - `tools.py`: the tool registry. Every tool has JSON schemas, a risk class (read/write/destructive) and a `replay_safe` flag. Built-ins:
    - `list_deployments`, `describe_deployment`, `predict`, `list_runs`, `get_run` (read)
    - `comment_on_run` (write)
    - `rollback_deployment` (destructive)
    - `deployment:<slug>` tools built from the manifest.
  - `platform.py`: tools call the platform's REST routes in-process (httpx ASGITransport), as the run's initiator, with a 5-minute JWT. Authorization is therefore the REST authorization.
  - `model_port.py`: one JSON decision per step through the workspace LLM provider (`LLMRouter.build_provider`; no vendor SDK). `ScriptedPort` and `set_port_factory` are there for tests.
  - `executor.py`: the durable loop.
    - Runs are claimed by compare-and-set with a lease; every step is committed before and after its effect.
    - Caps on steps, tool calls, write calls, tokens and wall-clock time (time waiting for a person does not count).
    - Each tool call gets an idempotency key `sha256(run:seq)`.
    - Restart rule: read and replay-safe calls run again; any other write fails the run with `agent_tool_outcome_unknown`.
    - Policy denials (`agent_tool_not_allowed` / `denied` / `args_invalid`) go back to the model.
    - An output that does not match the output schema is sent back to the model.
    - Tool output is capped and fenced as untrusted data.
  - `approvals.py`: approvers are `model_approvals.approver_ids`. Nobody approves their own run unless nobody else could. Decisions are idempotent; a rejection is shown to the model. Webhook `agent.approval_requested`.
  - `tracing.py`: an agent span for the run, plus llm and tool spans. Finished runs are written to GenAI traces (source `agent`, `session.id` = run id), so ragops session and tool metrics should work on them. Seam: `register_trace_sink`.
  - `dispatch.py`: `Job(kind="agent_run")`, on Redis or the in-process thread pool. Worker handler registered in `worker.py`.
  - `limits.py`: the evaluation caps.
  - `permissions.py`: the RBAC map.
- **API** (`api/agent_runtime.py`, OpenAPI tag `agent-runtime`). All routes are under `/api/v1/workspaces/{ws}/`:
  - `agent-catalog`
  - `agents` (GET/POST)
  - `agents/{id}` (GET/PATCH)
  - `agents/{id}/versions` (GET/POST)
  - `agents/{id}/runs` (POST)
  - `agent-runs`, plus `/{id}`, `/{id}/steps?after_seq=`, `/{id}/trace`, `/{id}/cancel`
  - `agent-approvals`, plus `/{id}/decision`
  - Roles: viewer reads, member writes (demo accounts blocked), the decision route needs an approver.
- **Tool manifest:** `GET /api/v1/deployments/{slug}/tool-manifest` (in `api/agent_tools.py`, scope read or predict). It turns a deployment into one JSON-schema tool: rows schema from the columns, enums for categories, output schema, risk, how to invoke it. No training rows are included.
- **Caps** (`PlanLimits` + `PlanLimitsRead` + web type), evaluation values in brackets: `max_agents` (5), `max_agent_runs_per_day` (50), `max_agent_steps` (12). New plan-limit keys `ai_agents` and `agent_runs_per_day`.
- **Settings:** `PYCARET_AGENTRT_WORKERS` (2), `_TOOL_OUTPUT_CHARS` (8000), `_MAX_STEPS` (50), `_MAX_TIMEOUT_SECONDS` (1800).
- **Errors:** 32 `agent_*` codes, en+es. The 14 stored-only codes are in `tests/_error_codes.py` EXTRA, and `AgentError` is now one of the scanned helpers.
- **Web:** a new "Agents" tab in the Models section (`components/agentrt/AgentsPanel.tsx`, `api/agentrt.ts`). It covers:
  - the agent list, and a create form (tools with risk pills, write mode, step cap)
  - running an agent with a task, following its steps (polling), cancelling, and the stop reason shown through the error catalogue
  - the approval inbox (approve or reject with a reason).
  - Help tips: 9 `(?)` entries (`help/workspace.json` `agent*`, en+es). UI strings are in `genai.json` `agents`, en+es.
- **Docs:** `apps/site/content/docs/{en,es}/api/ai-agents.mdx`, nav entry, es page stamped. Release notes: section "agentcore" in `handoff/ledger/release-notes-int21.md`.

## Tests (Docker, testrig)

| Label | HEAD | Files | Result |
|---|---|---|---|
| agentcore-1 | bf71f75f6 | agent_runtime, error_codes, agent_tools, int21c cap test | collection error: the aliased `client` fixture is named `_pw_client` (fixed) |
| agentcore-2 | fixture-fix commit | same | 36 passed, 4 failed: 1 mine (self-approval vs forbidden order, fixed); 3 in `test_error_codes.py` are pre-existing (`scale_dataset_too_large_for_memory` has no string on the int21 base, not agent codes) |
| agentcore-3 | 959fd65a3 | `test_agent_runtime.py` | **28 passed** |
| agentcore-4 | 959fd65a3 | web: tsc (whole project), eslint on new files, vitest agentrt + HelpTip + i18n + models.i18n | **57 passed, tsc/eslint clean** |

## Not done / next slices

- **Triggers** (cron, event, webhook): needs the leader lock first (leaderlock branch). The seam is `dispatch.start_run(..., trigger=...)`.
- **Second model backend** (gateway endpoint alias via `llm_endpoints.internal.chat_once`, which brings budgets and USD cost per run); only the workspace provider exists. Token counts are estimated (~chars/4); `cost_micro` stays 0.
- **Stale-lease sweeper** in the scheduler: a run that crashes in-process fails right away, but one whose worker process dies stays `running` until something calls `execute` again.
- Not built yet:
  - multi-agent (`agent.call`)
  - MCP-declared external tools and the egress allow-list
  - guardrail packs, memory, eval-on-publish, publishing an agent as an endpoint or MCP tool
  - MCP server tools for agents
  - a separate agent identity (seam: `PlatformClient.token_for`)
  - editing a version from the UI (the API supports it)
  - a stand-alone Approvals entry in the nav
- Ragops (`feat/studio-v2-ragops`, not on this base) was read only. Agent traces carry `session.id` and `tool` spans, so its session and tool-metric views should pick agent runs up after integration. This is not verified.
- **Not run:** the `apps/site` build, the full API suite, and an upgrade/downgrade test of migration `d3a7c1e5b9f2` on its own (the suite runs it).
- **Integrator:** `d3a7c1e5b9f2` is another head off `a8c2e4f6b1d3`, so it needs the Alembic merge migration. Expected conflicts: `config.py`, `api/billing.py`, `billing/plans.py`, `openapi.py`, `app.py`, `worker.py`, `auth/scopes.py`, `errors.json`, `_error_codes.py`, `types.ts` `PlanLimits`, `nav.ts`.
- No new dependencies. No WorkforceAI, no docs/revamp.
