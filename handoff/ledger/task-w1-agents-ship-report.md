# Report: wave 1 package `agents-ship` (2026-12-14)

Branch `feat/w1-agents-ship`, worktree `.worktrees/w1-agents-ship`. Base `feat/studio-v2-int22` (9e4ec85b9) plus a merge of `feat/studio-v2-agentcore` at 959fd65a3. That is agentcore's latest commit, so nothing is left to merge again.

## Alembic

- Revision `0d0593f1f307`, with `down_revision = ("b3d5f7a9c1e2", "d3a7c1e5b9f2")`.
- Once agentcore is merged, the branch has two heads: int22 and agentcore. This migration is also their merge point, so the branch keeps a single head.
- The integrator folds it into the wave-1 merge migration. If int22 merges agentcore with its own merge revision first, this file's `down_revision` becomes that merge revision.
- `test_leader_lock.test_migration_chain` used a regex that cannot read a tuple `down_revision`. It now checks for a single head through Alembic's script graph.

## What was built (on agentcore's runtime, not duplicated)

- **Agents page** (`WEB/pages/Agents.tsx`, `components/agentrt/*`). It has 11 tabs:
  - Builder: form and JSON, model, instructions with a prompt-registry picker, tools by family with risk classes and per-tool approval, limits, memory, RAG, guardrails, budget, run-as.
  - Versions, with a line diff.
  - Playground, with a step trace and polling by `after_seq`.
  - Runs, Approvals, Triggers, Publish, Memory, Evaluations, Identity and Budget.
- **Hosted chat page** `/a/:token` (`PublicAgentChat.tsx`). Costs page gets an AI agents section. The Usage page gets 5 new rows. Webhooks gets 3 agent events.
- **Spec** (`agent_runtime/spec.py`).
  - Optional keys: `model` (an `endpoint` alias, so the gateway's budget and guardrails apply), `run_as`, `memory`, `rag`, `guardrails` (RagOps policy shape), `budget`. The keys are optional so older specs hash the same.
  - Typed tool families: `rag:`, `ask_data:` (metrics and row security of the source), `saved_query:` (analyst-sql seam: REST `queries/saved/{id}/run` once installed), `agent:` (multi-agent, depth cap).
  - New built-ins `remember` and `recall`.
- **Triggers** (`triggers.py`).
  - Schedule: `ScheduledJob` kind `agent_trigger`, with one line added to `scheduler.JOB_HANDLERS`.
  - Webhook: `POST /api/v1/agent-hooks/{id}`, authenticated by the trigger's secret.
  - Event: rides on `webhooks.fire_event` (one append-only hook) until the activity bus exists. An agent never triggers itself.
  - Pipeline: `@handler("agent")` plus the `agent` step type, both registered from `pipedag/steps.py` only.
- **Publish** (`publish.py`, `api/agent_ship.py`).
  - An alias pinned to a version.
  - OpenAI-compatible `POST /llm/v1/agents/{alias}/chat/completions` (a one-shot SSE when `stream`), and `model="agent:<alias>"` on the gateway (one block in `llm_endpoints/gateway.py`).
  - Workspace route `POST /workspaces/{ws}/agent-chat/{alias}`, used by the SDK and MCP.
  - Hosted chat page and embed. Anonymous visitors run as the publisher, and every tool that is not read-only waits for an approver. Allowed origins, a daily cap and an IP rate limit apply.
  - New API-key scope `agent`.
  - MCP tools `list_published_agents` and `ask_agent`.
- **Regression gate.** Moving an alias needs an evaluation of the new version on the gate set, at or above the threshold, and not below the current version. Otherwise the move gets 409 `agent_gate_failed`, and the reason is kept on the publication.
- **Memory** (`memory.py`).
  - Threads: the last N messages go in the prompt, and at most 200 are kept. The reply is written in the same commit that finishes the run.
  - Long-term items per agent, with retention, a per-agent ceiling, the evaluation cap and a BM25 recall written here. No vector dependency.
- **Evaluations** (`evals.py`).
  - Task sets: expected answer, LLM-eval checks, a judge rubric (`ragops.judges.verdict`), required and forbidden tools, max steps.
  - One run per task. Write and destructive tools are recorded but simulated (`agent_eval_simulated`), never executed and never sent for approval.
  - The last run to finish scores the evaluation, using a compare-and-set so only one run does it.
- **Identity** (`identity.py`). Admins only (`apikey.manage`). Creates a service user, a role no higher than the admin's own, and a workspace-bound key with read/predict/write scopes. The key is stored encrypted and never shown. These service users are excluded from the seat count. The default stays "as the initiator", because the owner decision is still pending.
- **Costs and budgets.**
  - Per run: `budget.max_cost_usd` stops the run with `agent_limit_cost`.
  - Per agent: a monthly budget (`monthly_budget_micro`) gives 402 `agent_budget_exceeded` before a new run and stops running ones.
  - `GET /workspaces/{ws}/agent-costs` reports cost per agent.
- **Caps** (PlanLimits, PlanLimitsRead, Usage).
  - New caps: `max_agent_triggers` 5, `max_agent_publications` 3, `max_agent_memory_items` 500, `max_agent_eval_cases` 20.
  - Usage rows: `ai_agents`, `agent_runs_today`, `agent_triggers`, `agent_publications`, `agent_memory_items`.
- **RBAC and tags.** Every route is in `permissions.SHIP_ROUTE_ROLES` (checked by a test). In the central `authz`, the tag rules `agent-runtime`, `agent-hooks` and `agent-gateway` were added, plus overrides:
  - decision → `approval.decide`
  - publishing → `deployment.manage`
  - triggers → `schedule.manage`
  - identity → `apikey.manage`
  - agent chat → `llm.use`

  New OpenAPI tags: `agent-hooks`, `agent-gateway`, `agent-public`.
- **Errors and docs.** 33 new codes in `errors.json` (en and es); the 2 that are stored but never raised are in the `_error_codes.EXTRA` list. The `webhooks` event list gains `agent.run_finished`, `agent.approval_requested` and `agent.published`. SDK gets `client.agents`. Docs pages `api/agent-publishing` and `api/agent-operations` (en and es, stamped), with a "Next" section added to `api/ai-agents`.

## Seams (other packages)

- **inbox-activity:**
  - `ship.emit_activity` uses a `try` import of `activity.emit` for `agent.run_finished`, `agent.run_failed` and `agent.published`.
  - Their `activity/approvals.py` already lists agent tool calls, so I added no `agent_runtime/inbox.py`, which would have duplicated them. Suggestion for them: link to `/workspaces/{ws}/agents/{agent_id}?tab=approvals`.
- **bi-rls:** its embed tokens only accept `data_source` and `dashboard`. The chat page uses its own revocable token (`age_<id>.<secret>`, stored as sha256), and takes `bi_security.embed.embed_headers` through a `try` import. Switch to bi-rls tokens once they accept an `agent` kind.
- **analyst-sql:** the `saved_query:` tool and the catalogue code against `POST /workspaces/{ws}/queries/saved/{id}/run` and `db.SavedQuery`. Both are inert until that branch is merged.
- **entity-graph:** no lineage edges are written yet (tool → agent). This is a follow-up through `entities.link`.

## Shell-file edits (append-only, for the integrator)

- `App.tsx`: lazy imports for `Agents` and `PublicAgentChat`, and the routes `/a/:token` (public), `/workspaces/:wsId/agents` and `/workspaces/:wsId/agents/:agentId`.
- `nav/routes.ts`: `public.agentChat`, `workspace.agents` and `workspace.agent`, plus a MAIN_NAV `agents` child under models (`Bot` icon).
- `nav.json` gets `crumbs.agents`, `crumbs.agent` and `subItems.agents`. `common.json` gets three `app.pageTitles` keys.
- `BootstrapGate.tsx`: `/a/` is always public.
- Backend shared files: one line each in `app.py`, `openapi.py`, `scheduler.py`, `webhooks.py`, `gateway.py`, `pipedag/steps.py` (appended), `billing/plans.py` (labels, and agent identities not counted as seats), `api/billing.py`, `config.py`, `auth/scopes.py` and `authz.py`.
- `RegisteredModels.tsx` was not touched, so agentcore's Models › Agents tab still exists. nav-personas can replace it with a link to the page.

## Dependencies

None added.

## Tests (Docker, `handoff/testrig`)

**Python, `w1-agents-ship-1`:** 367 passed, 5 failed.

- Everything in `test_agents_ship.py` (23 tests) passed, as did `test_agent_runtime`, `test_pipedag`, `test_billing`, `test_error_codes`, `test_webhooks_events` and SDK `test_agents`.
- Two failures already exist on the base, not from this package:
  - `test_authz_routes::test_reads_need_read_permissions` (enterprise `evidence-packs` GET needs `audit.read`);
  - `test_llm_endpoints::test_every_llm_write_route_is_restricted_for_demo` (ragops guardrails PUT routes).
- Three MCP failures came from a base bug. `get_notebook_server_connect` had no `TOOL_SCOPES` entry, so no MCP server could be built. I made a minimal fix (commit 36db40da9). Reruns: `w1-agents-ship-3` (catalogue test passes; 1 MCP test failed on the data notice, a test bug, fixed) and `w1-agents-ship-4` (MCP agent tools 3/3 pass).

**Node, `w1-agents-ship-2`:** tsc 0, eslint 0, vitest 304 of 306.

- One failure was mine: an es help placeholder (`<nombre>` instead of `<name>`). It is fixed and not rerun; the change only touches the help string.
- One failure already exists on the base: `routeCoverage` lists `/workspaces/:wsId/dashboards` (the P0 Dashboards collision).

## Matrix rows

**Moved to REAL:**

| Row | Capability |
|---|---|
| AE-16 | Agent definitions run, with a full page |
| AE-20 | Approval of write tool calls, inbox seam; chat page and evaluations never act alone |
| AE-21 | Traces sink verified by the agentcore test and kept |
| AE-22 | Triggers |
| AE-23 | Publish: OpenAI-compatible, chat page and widget, MCP |
| AE-24 | Memory |
| AE-25 | Multi-agent `agent:` tool with a depth cap, tested |
| AE-26 | Evaluation and regression gate |
| AE-27 | Cost per agent and budgets |
| AE-32 | Agent identity option |

For other personas, U§6 "MLE/DS model to AE tool": the tool catalogue now lists deployments, RAG pipelines, data sources (governed ask with row security) and saved queries. Only the lineage edge is missing. U§6 "AE agent to DA": chat page and embed, REAL. The dashboard "Ask" panel is not built; it belongs to bi-depth.

**Touched, still not REAL:**

| Row | Status | Why |
|---|---|---|
| AE-19 | PARTIAL | Agents consuming external MCP tools: agentcore's spec has no MCP declarations and this package did not add them. Needs an egress allow list and remote auth design. |
| AE-30 | ABSENT | Visual builder: a form plus JSON only; not in this package. |
| AE-31 | PARTIAL | Framework adapters: not in scope. |

The AE-32 default stays "initiator" until the owner decides.

## Known gaps / follow-ups

- Version `created_by` and approval `requested_by` are ids, not names.
- The public chat page cannot reload a session's history.
- Trigger `last_error` is free text.
- An agent cannot be deleted, only archived, and archived agents still count toward `max_agents`.
- Playground threads appear as `manual:<key>`.
- A published-agent call waits up to `PYCARET_AGENTRT_PUBLISH_WAIT_SECONDS` (60) on a threadpool thread, with no database connection held while waiting.
