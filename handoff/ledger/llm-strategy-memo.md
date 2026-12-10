# LLM strategy: mlflow.es and workforceai.es (2026-11-23)

Read-only review. Code at studio-v2 `6d451d31` and WorkforceAI `Playground` `2fd2c9b`. Nothing was run and production was not inspected. Days = one focused developer/agent, reviewed. Paths: **M** = `services/api/pycaret_server/`, **W** = `Playground/`.

**Short answer.** Yes, there is real synergy, and it runs mainly from *our models to their agents*. Build (1) "any deployed model becomes an agent skill", then (2) a small LLM endpoints layer where customers bring their own keys or servers, then (3) LLM evaluation. Do not serve LLMs from our VPS, and do not embed LiteLLM.

## 1. What exists today

| | mlflow.es | WorkforceAI |
|---|---|---|
| LLM | Internal advisor only: one active provider per workspace, forced JSON, no streaming, no token or cost record (`M llm/router.py`, `LLMConsultation` in `M db/models.py`). Works with Anthropic and OpenAI. "Ollama" and "custom" are listed but disabled (`apps/web/src/pages/LLMSettings.tsx:54`), although the OpenAI client already takes a `base_url`. 30 calls / 5 min per user | Provider router with failover, per-role models, own keys sealed per organization, and **a "custom" OpenAI-compatible provider already live in code** (`W agent-runtime/app/providers.py`, `W backend/internal/application/llmcreds.go`) |
| Network safety | Strong: address pinning, private ranges blocked, opt-in for self-hosted (`M security/egress.py`) | Strong for tools (`webtool/netguard.go`), **missing for the LLM `base_url`** (see P1) |
| Tools | MCP server, 11 tools (`packages/mcp-server`), **off in production**; no tool to list deployments or read their input columns | Go "Tool Gateway": per-agent grants, approvals, limits, audit, untrusted-data handling (`W backend/internal/gateway`). Connectors are a JSON manifest plus a 250-320 line adapter. **No MCP client.** Generic API connector is **GET only**, so it cannot call predict |
| Models as API | `POST /deployments/{slug}/predict`, `GET /deployments/{id}/endpoint` (columns + example); guarded retraining | Consumes nothing from mlflow |
| Keys, tenants | Scopes read/write/predict/admin. Keys are personal: **workspace-bound keys are refused** (`M api/api_keys.py`), so one key reaches every workspace its owner is in | Organizations with Postgres row-level security, API tokens, vault, OIDC SSO, SCIM, outbound webhooks, inbound data inboxes |
| Billing | ONVO (test mode), Pro $99 / Team $399 | ONVO, Pro $29 / Max $99 with a hard AI spend cap (`W backend/internal/policy/plans.go`) |

**Fix first (found while reading, not exploited):**
- **P1 (WorkforceAI).** For "custom", `validateBaseURL` accepts http and private hosts. The runtime that makes the call sits on the same Docker network as Postgres, storage and the backend, with no address check. Anyone who signs up owns an organization, so this is a blind SSRF if production allows `custom` (the compose comment says it does). Reuse NetGuard, ~1 day. Until then, remove `custom` from `ALLOWED_PROVIDERS`.
- **P2 (WorkforceAI).** `crewai>=1.0` is unpinned. The local venv (1.15.23) has LiteLLM only as an optional extra and not installed, so it is probably unaffected by the incidents in section 2a. Confirm in the production image, then lock versions.
- **P3 (mlflow).** Enforce workspace-bound keys. No agent integration should ship before this.

## 2. Options for "deploying LLMs"

**(a) LLM endpoints (gateway): recommended, thin, ours.**

| | LiteLLM proxy | Bifrost / Portkey | Own thin router |
|---|---|---|---|
| Licence | MIT except `enterprise/` ([LICENSE](https://raw.githubusercontent.com/BerriAI/litellm/main/LICENSE)). Audit logs, org/team admins, per-team logging and per-model budgets per key are paid ([docs](https://docs.litellm.ai/docs/enterprise)) | Reported Apache-2.0 / MIT ([comparison](https://dev.to/pranay_batta/best-open-source-ai-gateway-in-2026-2flb), secondary) | Ours |
| RAM | Vendor: start at 1 vCPU + 4 GiB per worker, plus Postgres ([docs](https://docs.litellm.ai/docs/proxy/prod)) | No measured figure found | ~150-250 MB (estimate) |
| Tenants | Second user/key system to keep in sync | Same | Uses our workspaces, roles, egress guard |
| Security in 2026 | PyPI/Docker backdoor in March ([Snyk](https://snyk.io/articles/poisoned-security-scanner-backdooring-litellm)) and again 21 Oct, v1.107.0 ([BleepingComputer](https://bleepingcomputer.com/news/security/litellm-release-pipeline-hacked-to-distribute-info-stealer-malware), [Mend](https://www.mend.io/?p=26750)); critical pre-auth SQL injection ([LiteLLM](https://docs.litellm.ai/blog/cve-2026-42208-litellm-proxy-sql-injection)) | Not assessed | Our responsibility, small surface |
| Effort | 1-2 wk + permanent patching | 1-2 wk + sync | **~3 wk** |

Two protocols cover almost everything: OpenAI-compatible (OpenAI, Gemini, DeepSeek, Ollama, vLLM, llama.cpp, LM Studio, RunPod, a customer's own LiteLLM) and Anthropic. Separate small container: long streams must not hold API threads.

**(b) Local models.** *Customer server: yes, as a feature of the self-hosted licence (~2 wk).* Optional Ollama profile in our installer, hardware check, catalogue with size/RAM of openly licensed models (e.g. [Gemma 4](https://opensource.googleblog.com/2026/03/gemma-4-expanding-the-gemmaverse-with-apache-20.html)), vLLM when there is a GPU. Ollama's API has no login ([SANS](https://www.sans.org/blog/your-local-ai-server-is-not-local-finding-exposed-ollama-hosts-without-crossing-line)): never publish its port, always go through our endpoint. *Our VPS: no.* Published CPU-only results: 1B ~19-28 tok/s, 3-4B ~7-10, 7-8B ~3-4 ([It's FOSS](https://itsfoss.com/testing-local-llms-without-gpu), laptop); 7-8B 3.2-4.5 tok/s using ~4.3-5.2 GB on four Xeon cores ([test](https://dev.to/manoir_yantai_f22f01340f0/-running-llms-on-cpu-in-2026-real-benchmarks-from-a-4-core-xeon-server-a-4-57c6)). That is one user on idle cores; ours also train models and run three products. WorkforceAI allows up to 4,000 output tokens per task and times out at 120 s (`cost_control.py`, `crewai_engine.py:118`): at 7 tok/s a full answer takes ~9 minutes.

**(c) Customer's rented GPU: yes, as presets (~3 d each, after a).** RunPod vLLM and Modal expose OpenAI-compatible URLs ([RunPod](https://docs.runpod.io/serverless/vllm/openai-compatibility), [Modal](https://modal.com/docs/examples/llm_inference)). v1 = guide, paste URL/key, test; creating GPUs through their API comes later with a forced idle timeout. RunPod 24 GB lists from $0.75/h ([pricing](https://www.runpod.io/pricing)): ~$550/month always on, ~$45 at 2 h/day. Their account, their bill.

**(d) Evaluation, prompts, fine-tuning: our real difference.** Evaluation first (~2 wk): run N models/prompts on a dataset, score by exact match, metric or judge, compare quality/cost/latency on our leaderboard, promote the winner to an endpoint alias. Prompt versions in the registry (~1 wk). Fine-tuning last, only through the customer's provider or GPU. Message: *"your LLM labels tickets; mlflow trains a small classifier that does it nearly free"*. Provider terms restrict training competing models; Anthropic explicitly allows specialized classifiers ([support](https://support.claude.com/en/articles/12326764-can-i-use-my-outputs-to-train-an-ai-model)).

**Risks and controls.** SSRF: existing egress guard, https only, no redirects. Abuse: no shared platform key, keys only for verified accounts. Cost runaway: budget *reserved before* each call, max output tokens, hard stop at 100%. Privacy: store metadata only by default; text logging opt-in with retention. Name: open-source MLflow already has a product called [AI Gateway](https://mlflow.org/ai-gateway); say "LLM endpoints" and get trademark advice.

**Order: a, d (evaluation), b (self-hosted), c, then fine-tuning.**

## 3. Synergy, ranked by value/effort

| # | Integration | Value | Effort |
|---|---|---|---|
| **1** | **Deployed model = agent skill** (lead score, churn, demand, routing) | High | ~9 d |
| **2** | **LLM endpoints as a WorkforceAI model** (budgets, fallback, evaluation) | Medium-high | ~4 d after (a) |
| 3 | Work outcomes (approved/rejected, corrected category) become a labelled dataset, opt-in | High, unique | ~12 d |
| 4 | Drift/retrain events reach an agent, which proposes retraining; a person approves | Medium | ~5 d |
| 5 | Agents query datasets (aggregates, row limit) | Medium | ~5 d |
| 6 | One price for both; later shared sign-in | Commercial | 2 d / 10+ d |

**Do NOT:** merge databases or user tables; link tenants by matching email; run WorkforceAI's *platform* model through mlflow (one outage would stop both); resell tokens; build a general MCP client first (the gateway's grants/approvals model is stronger and a manifest connector is faster); give agents `write`/`admin` keys; collect conversations silently.

### 3.1 Deployed model as agent skill
**Journey.** Deployment page > "Use in WorkforceAI" > choose models > key shown once > WorkforceAI Connections > mlflow > paste > choose agents. The salesperson agent answers "Lead 82% likely to close, model `lead-score` v3".

**Contract (mlflow).** New `GET /api/v1/agent-tools` (predict scope): `[{slug, title, description, task, target, columns:[{name,type,required}], version, max_rows}]`. Existing `POST /deployments/{slug}/predict` `{"rows":[{...}]}` returns `predictions[{prediction, probabilities}], request_id, ignored_columns`. MCP gets matching `list_deployments` and `describe_deployment`; then switch `/mcp` on.

**Changes.** *mlflow (4 d):* key bound to workspace + allowed deployments; the endpoint; button; plain-language description per deployment; "do not store inputs" switch (`PredictionLog.request_sample` keeps rows today). *WorkforceAI (4 d):* `providers/mlflow.json` with `model.list`, `model.predict` (read class; max 50 rows) and an adapter; es/en text. *1 d* end to end.

**Security.** Scope `predict` only, expiry, revoke on either side; stored in WorkforceAI's vault; host fixed to app.mlflow.es or a guarded self-hosted URL; granted per agent; results treated as data; unknown columns shown, never guessed; decisions about people stay with a human approval. Later `model.retrain` needs a new `retrain` scope and *always-approval*: today "run now" needs workspace admin and runs synchronously (`M api/schedules.py:499`).

### 3.2 LLM endpoints as a WorkforceAI model
**Journey.** In mlflow: add provider key or own server > create alias `support` (primary, fallback, $50/month) > test. In WorkforceAI: AI model > "mlflow" > paste key > choose alias.

**Contract.** `POST https://app.mlflow.es/llm/v1/chat/completions` (OpenAI format, streaming, tools, JSON mode), `/embeddings`, `GET /models` (aliases only). `Authorization: Bearer pck_...`, scope `llm`. 402 `llm_budget_exceeded`, 429 + Retry-After, 502 `llm_all_failed`. Tokens in the body, `x-mlflow-cost-usd`, `x-request-id`. Fallback only before the first byte is sent.

**Changes.** *mlflow:* option (a). *WorkforceAI (4 d):* preset over "custom"; send JSON mode (today skipped for custom, `crewai_engine.py:338`); charge the reported cost instead of the default rate; P1 fix; role quality test before enabling.

**Security.** Key bound to one workspace and a list of aliases; provider keys encrypted and never returned; provider allowlist per workspace; no text stored by default. With an own key WorkforceAI has no platform fallback (`byo_only`), so our status and alias fallback matter: explain it on screen.

## 4. Recommendation

| Step | Scope | Days |
|---|---|---|
| 0 | P1, P2, P3 | 3 |
| 1 | **First release: model as agent skill** + MCP on | 9 |
| 2 | LLM endpoints v1: own keys, OpenAI-compatible + Anthropic, aliases, budgets, fallback, usage page; WorkforceAI preset | 15 + 4 |
| 3 | LLM evaluation + prompt versions | 15 |
| 4 | Self-hosted Ollama profile; RunPod/Modal presets | 13 |

Go/no-go before step 3: 3 real customers using step 1 or 2. **Needs from the owner:** approval for a WorkforceAI branch; one friendly customer with both products; one provider key and a ~$20 test budget; a privacy/terms update (new data flow between products); ONVO decision only when bundling.

**Open decisions (with my pick)**
1. **Where to build?** *Pick: new code in the clean `mlflow-es` repo, from new specs; start the WorkforceAI connector now.* Building in the old repo adds work to the licence problem.
2. **Who pays for tokens?** *Pick: customer's own keys/servers only.* No resale in year one.
3. **Store prompts and answers?** *Pick: off by default, opt-in per endpoint, 30 days; outcome datasets only with written organization consent and personal data removed.*
4. **How to bundle?** *Pick: link by key now and a simple discount; shared sign-in only after ~10 shared customers.*

*Not verified: VPS free memory, production settings of either product, Modal and Hugging Face current prices (sources conflict), prompt-reading speed on our CPU, RAM of an own router.*
