# Report: genai-compat (WAVE 2)

Branch `feat/w2-genai-compat`, worktree `.worktrees/w2-genai-compat`, `feat/studio-v2-int22` merged (a76b45a01+). Migration `6e7e7e2b9ea5`, down `18ee2bef8677` (re-chained over pred_sink; the integrator's merge migration handles other wave-2 heads). New dependencies: none (the official client exists only in the throwaway conformance image). New settings: none.

## Built
See the "genai-compat" section of release-notes-int21.md: MLflow-protocol traces (3.0 and 2.0), traces.json data, assessments, prompt registry over the registered-model routes, OTLP at /v1, semantic-convention mapping (MLflow, OpenLLMetry, gen_ai.*), SDK handlers (LangChain/LangGraph, OpenAI Agents SDK, LlamaIndex), red team with gate, docs en+es, coded errors en+es. Also fixed: `experiments/create` now keeps `tags`; authz override for prompt `render` (viewer POST was 403).

## Verified (Docker)
- Conformance, official 3.x client (mlflow 3.18.1): genai.traces, genai.prompts, genai.traces_manage, genai.otlp PASS (g4); genai.prompts_manage PASS (g6).
- Conformance, 2.x client (2.22.5, x2): 14 pass; genai checks that need 3.x skip; genai.otlp PASS. 5 failures were outside this package (experiments tags: fixed in server; 4 script scoping errors: fixed in harness).
- pytest (w2-genai-compat-2/3): test_genai_compat, test_redteam, test_genai_prompts, test_genai_traces, test_tracking_compat_registry, test_authz_routes and SDK test_genai: all pass after fixes (121 tests; the one failure was fixed and passed in run 3).

## Pending
- Pending in prod: 2.x conformance rerun with the two fixes (x3 never got a slot); full-suite single-head check once other wave-2 migrations merge.
- Pending: integrated web build (only en+es errors.json changed on the web side; no web test or build was run).
- SDK test_ragops red_team case was in the first run only as part of the shared file set; not rerun after the merge.

## Deviations (documented in docs)
Prompt names lowercase `[a-z0-9._-]`; identical text returns the latest version; no prompt rename; no stages; assessments live in their own table (not mirrored into native feedback); red-team detectors are heuristics (advisory); attack count capped at 10x sim_scenarios (no dedicated plan-limit field).

## Matrix rows
AE-5, AE-28, AE-31 and DS-11: REAL for the 3.x client (conformance green); 2.x trace/prompt parity not applicable (client has no GenAI routes).
