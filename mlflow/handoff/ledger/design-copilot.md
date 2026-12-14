# Design: Copilot ("describe what you want to predict")

Branch feat/studio-v2-copilot. Models: Databricks Genie/Assistant, Hex Magic, Plexe, Akkio chat-to-model.

## What
A box at the top of the "New pipeline" dialog: the user writes a goal in plain words ("quiero saber que clientes se van a ir el mes que viene"), picks or uploads a dataset, and gets an advisory proposal shown as editable choices. Nothing runs and nothing is saved until the user clicks "Create pipeline", which uses the normal `POST /projects/{id}/pipeline-specs` (full validation).

## API
`POST /api/v1/llm/copilot-propose {workspace_id, data_source_id, goal (3..1000), include_sample=true}` -> 200
`{consultation_id, source: llm|rules, note: no_llm|llm_failed|null, field_sources{task,target,template}, proposal{task,target,drop_columns[{column,reason,reason_code,kind,source}],template{id,title,task,overlap_pct,reason},pipeline_name,steps[],model_selection}, suggested_action, reasoning_summary, risk_flags[]}`.
Accept/reject is recorded with the existing `POST /llm/consultations/{id}/decision` (now also for type `copilot_proposal`).
No new error codes: reuses workspace_not_found, data_source_not_found, workspace_id_mismatch, your_workspace_role_cannot_run_llm_consultations (+ shared 429).

## Gateway and policy
Goes through `LLMRouter.consult` with the workspace's own provider setting (BYO key or local/ollama/custom base_url). Never a platform key: with no enabled provider the route does not call anyone. Same gates as other paid LLM routes: membership, writing role, shared per-user rate limit (`rate_limit_llm_user`), demo accounts blocked by the `/llm/` prefix. Router gained `ConsultationContext.max_tokens` (1500 here).

## Data model
No migration. Row = `LLMConsultation` type `copilot_proposal`: LLM path stores the validated advice (provider/model of the workspace); rules path stores a row with provider `rules`, model `deterministic`; a failed provider call keeps the audited error row. `suggested_config_json` = {task,target,drop_columns,template_id,pipeline_name,steps,algorithms}.

## Safety
- Prompt = one JSON document; goal capped at 600 chars; column names via `prompt_name_map` (cleaned, unique); max 80 columns; at most 3 example rows (opt-out checkbox), cells cut to 30 chars, e-mails and 7+ digit numbers masked; system prompt carries the untrusted-input rule.
- Output is validated by `sanitize_proposal`: task only from the engine's list; target and drop columns must exist in the data (or map back one-to-one from a shortened name); target never in drops; dropping every column rejected; template only from the registry; steps/algorithms re-validated by the pipeline assistant's sanitizer plus a schema simulation with the drops applied; links stripped from free text; every rejection is a risk flag. Time series: task/target proposed, steps/algorithms not.
- Rules cross-check always runs: id-like, constant and leakage-flagged columns (from the target-aware profile) are always offered as drops, whatever the model says.

## Rules fallback (no LLM or provider failure)
Keyword table (en+es, accent-free) -> use-case template; data-column overlap >= 70% also matches. Target = the matched template's target if that column exists in the data, else the single non-id column whose name words appear in the goal; task from the template, else the profile's `suggested_task`. Ties or nothing found -> empty (user picks), flags `no_target_found` / `no_task_found`. Algorithms from the template when the task matches.

## UI
`CopilotBox` inside `CreatePipelineDialog` (PipelineStudioList): textarea + "Suggest" button, sample-rows checkbox, HelpTip. Needs a data source chosen first (existing picker/upload). Result card: source badge (assistant / basic rules + reason), explanation, editable task select, target select (from profile), drop-column checkboxes with reasons, template chip, algorithm list, risk flags. "Use this proposal" fills the dialog fields (name, task, target) and keeps steps/model selection/drops; the existing "Create pipeline" button then creates with `steps = [drop_columns step] + steps` and the proposed `model_selection`. Records decision accepted/rejected best-effort. es+en strings in studio.json; works at 375px, light/dark.

## Limits
Goal 1000 chars, 1500 output tokens, 3 sample rows, 40 drops, 80 prompt columns. Shared LLM rate limit.

## Open questions / decisions for the owner
- DECISIONS.md:94 says the target is never inferred from column names; here the target is inferred from the user's own goal words (rules) or the model, and always shown for confirmation. Flagging it.
- Entry point is the New pipeline dialog (project exists). A project-less "new project" entry would need a project creation step: not done.
- Example rows go to the workspace's own provider by default (opt-out checkbox); local models never leave the machine.
