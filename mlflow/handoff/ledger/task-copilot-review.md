# Security review: COPILOT (feat/studio-v2-copilot, head b535faae)

Reviewer: security (read-only; no tests run). Scope: `git diff main...HEAD`, backend `api/copilot.py`, `llm/consultations/copilot.py`, router/schema/llm.py touches, web `CopilotBox.tsx`, `PipelineStudioList.tsx`.

## Verdict: CHANGES (1 MUST, 4 SHOULD, 4 NIT)

The core design is sound: the model is advisory only, its output is whitelisted field by field, nothing is executed, and the pipeline is created by the client through the normal validated route. The one blocking item is an information-exposure path through the stored prompt.

## What was verified OK
- LLM output is never executed or used as path/URL/SQL/HTML. `sanitize_proposal` (copilot.py:270-374) accepts task only from `TASKS`, target and drop columns only via the one-to-one `_resolver` (real names), template only via `get_template`, steps/algorithms via `ps.sanitize_suggestion`, then `_final_steps` re-simulates the schema (api/copilot.py:134-172). Free text goes through `clean_text` + `plain_text` (links stripped). Pipeline creation still goes through `POST /projects/{id}/pipeline-specs` (PipelineStudioList.tsx:336-345).
- Prompt injection: goal, column names and cells go out in one `json.dumps` document; `UNTRUSTED_INPUT_RULE` is appended to the system prompt; names pass `prompt_name_map` (control/bidi stripped, 120 char cap, unique); cells cut to 30 chars with e-mail and 7+ digit masking; 3 rows, 40 columns, 80 columns in prompt; output capped at 1500 tokens (router.py `max_tokens`, honoured by the openai and anthropic providers). Worst case of a successful injection is a misleading proposal that the user must still confirm and the server re-validates.
- No platform key: `consult` uses only `get_active_setting(workspace)`; no enabled setting gives `NoLLMConfigured` and the rules path, with no provider call.
- Authz: workspace 404, then `_require_llm_caller` (membership, viewer/service_account 403, shared per-user rate limit `rate_limit_llm_user`=30 per 300 s), then data source 404, then `ds.workspace_id` mismatch 400 (api/copilot.py:242-251). `dataset_profile` re-checks access (SQL sources need the SQL role). Demo accounts: `RESTRICTED_PREFIXES ("POST","/llm/")` in demo.py:209 covers `/llm/copilot-propose` and the decision route. Cross-workspace dataset id is rejected before any data is read.
- Errors: no new codes; reused codes already have en+es. Response size is bounded (summary 4000, action 500, name 60, drops 40, flags 30, columns 500).
- XSS: every model-derived string (reasoning, reasons, flags, drop columns, template title, model ids, pipeline name) is rendered as a React text node; no `dangerouslySetInnerHTML`. Flag text is shown by code only through i18n. `pipeline_name` is sliced and re-validated server-side on create. en/es key parity checked for the added studio.json keys.

## MUST

### M1. Stored prompt exposes sample rows (and the goal) to every workspace member, including viewers
- `llm/router.py:242` stores `prompt=_truncate(ctx.user, 20_000)`; for copilot `ctx.user` includes `sample_rows` (copilot.py:247-248). `GET /workspaces/{id}/llm/consultations` and `GET /llm/consultations/{id}` (api/llm.py:967-1000, `_serialise_consultation` returns `prompt`) require only membership, and copilot rows have `project_id=None`, so the project filter never hides them.
- Concrete escalation: profiling a SQL/DB source needs the SQL role (`_require_profile_access`, data_sources.py:822-832). An editor with that role runs Copilot on a SQL source; any viewer (who cannot profile or preview that source) then reads real example rows of it, plus every other member's free-text goal, through the consultations list. This is the same class as the earlier CHATDATA finding.
- Fix (smallest): do not persist example rows. In `copilot_propose` build the stored prompt separately, for example add `stored_prompt: str | None = None` to `ConsultationContext` (router.py:~60), set it in api/copilot.py:281-291 to `json.dumps` of the payload without `sample_rows` (have `build_prompt` return both, or pop the key), and in router.py:242 use `ctx.stored_prompt or ctx.user`. Also hide `copilot_proposal` prompts from non-authors in `_serialise_consultation` callers (return `prompt=""` unless `row.created_by == user.id` or the caller is workspace admin), and add a test that a viewer's GET of a copilot row has no sample cell value. The rules-path row (api/copilot.py:211) stores only the cleaned goal; apply the same author/admin visibility.

## SHOULD

### S1. Example rows go to the third-party provider by default
- `CopilotRequest.include_sample` defaults to `True` (api/copilot.py:64) and the UI checkbox starts checked (CopilotBox.tsx `useState(true)`). Masking covers only e-mails and 7+ digit runs (copilot.py:166-179); names, addresses, free text and short IDs go out. Fix: default `False` for hosted providers (keep `True` only when the setting is local/ollama/custom base_url), or add a one-line disclosure next to the checkbox naming the provider; the HelpTip should state exactly what is sent.

### S2. No per-workspace cap on LLM spend or on profile work
- Only the per-user limit (30 per 5 min, shared) protects the workspace key; N members multiply it. Add a workspace-keyed `enforce_limit(request, "llm_ws", payload.workspace_id, <cap>, window)` in `_require_llm_caller` (api/llm.py:161) or in `copilot_propose`, with a coded 429 already shared.
- Each call runs `dataset_profile` up to twice (api/copilot.py:257 and 329), and for SQL sources that re-executes the SQL each time (cache is only for csv, data_sources.py:927-940). Fix: pass the same profile when the target is rules-guessed and unchanged, only recompute when `target` is known, and skip the second profile when `task` is already set and no leakage check is needed; for SQL sources count a call as 3 units against the limit.

### S3. Cross-workspace id oracle and ordering
- api/copilot.py:242-251: a data source id from another workspace returns 400 `workspace_id_mismatch` (confirms it exists) while an unknown id returns 404. Low risk (UUIDs), but cheap to unify: when `ds.workspace_id != payload.workspace_id` raise the same 404 `data_source_not_found`. Likewise `workspace_not_found` before membership check confirms workspace ids to outsiders (existing pattern across llm.py; note only).

### S4. Injection through other members' data shows up in the reasoning text
- Column names or cells written by another member (for example an uploaded CSV) can steer `reasoning_summary` / `suggested_action`, which are shown verbatim and not translated (CopilotBox.tsx reasoning paragraph). Links are stripped, so impact is misleading text only. Fix: cap `reasoning_summary` to ~1200 chars (copilot.py:`_post` uses 4000) and show the "assistant" badge/disclaimer already present; no further change needed otherwise.

## NIT
- N1. api/copilot.py:411-433: on `ConsultationFailed` caused by a postprocess/validation error the response is `source: "llm"` only if `llm_advice` is set; verify that the failed-row case always reports `source: "rules"`, and that `decide()` on an errored row (400 `only_a_successful_pipeline_suggestion_can_be`) is swallowed (it is, via `.catch`), so the audit stays empty. Consider returning the error row's id as `consultation_id: null` to avoid a dangling id.
- N2. api/copilot.py:255: `payload.goal` max 1000 but silently cut to 600 (`MAX_GOAL_CHARS`). Align the schema (`max_length=600`) and `GOAL_MAX` in CopilotBox.helpers.ts, or say so in the HelpTip.
- N3. copilot.py:207 `_template_cards(lang)` ignores `lang` (always sends English titles); fine, but drop the unused parameter.
- N4. api/llm.py:933 docstring and the 400 message still say only `pipeline_recommendation`; update the docstring to include `copilot_proposal`.
