# Security review round 2: COPILOT (feat/studio-v2-copilot, head ef35c7a4)

Read-only, from `git diff main...HEAD`; nothing run (VPS results: vitest 2050, pytest green, per the controller).

## Earlier items, checked against the code
- M1 (sample rows in stored prompt): FIXED. `ConsultationContext.stored_prompt` (llm/router.py) is used for the audit row; api/copilot.py:314 sets `cp.stored_prompt(user_prompt)`, which pops `sample_rows` (llm/consultations/copilot.py:254-263) and returns "" on unparsable input. The rules row stores only the cleaned goal (api/copilot.py:218). `_prompt_hidden` (api/llm.py:125-130) blanks the prompt of `copilot_proposal` rows unless caller is author, superuser or in ADMIN_ROLES (owner/admin/project_admin); applied on list (:1013), GET (:1031) and decision (:984). No other code path serialises LLMConsultation (grep).
- S1 sample opt-in: FIXED. `include_sample` default False (api/copilot.py:66); rows only added when true (copilot.py:249); UI default off with a provider-named tooltip.
- S2 workspace cap: FIXED. `llm_ws` limit keyed by workspace, 120 per window, non-csv sources count 3 (api/copilot.py:257-274). It is checked after the per-user limit and after the dataset check, so outsiders and viewers never reach it.
- S3 id oracle: FIXED (404 `data_source_not_found` for unknown and foreign ids, :254). `workspace_not_found` before membership remains (existing pattern).
- S4 reasoning cap, N1 (null consultation_id on failed model call, :459), N2 (goal max 600), N3, N4: present.

## New checks (no blocking finding)
- Authz: workspace 404, then `_require_llm_caller` (viewer and service_account 403, per-user limit), then dataset check, then `dataset_profile` (SQL sources still need the SQL role). Demo accounts blocked by the `/llm/` prefix. Unchanged and correct.
- LLM stays advisory: output whitelisted and re-simulated (`_final_steps`), nothing executed, pipeline created through the normal validated route. Prompt injection can at worst yield a misleading proposal.
- Errors: no new codes (404 and 429 reused, both have en+es).

## SHOULD (not blocking)
- S-a. `response_json` of a copilot row is not hidden from non-authors (api/llm.py:154, only `prompt` is blanked). If the user opted in to sample rows and the model quotes a cell in `reasoning_summary`, a viewer can read that fragment in the consultations list. Smallest fix: when `_prompt_hidden`, also return `response_json` without `reasoning_summary`/`suggested_action`.
- S-b. `record_decision` lets any editor record the single decision on another member's copilot row (api/llm.py:~958-975); the audit is then attributable to the wrong person. Restrict `copilot_proposal` decisions to the author or an admin.
- S-c. Old `copilot_proposal` rows stored before this fix still hold sample rows in `prompt` (only hidden from non-admin, non-author). The branch is unpushed so prod should have none; if any exist, scrub with a one-off update.
- S-d. Integration with feat/studio-v2-chatdata: both branches edit the `prompt=` line in llm/router.py (`stored_prompt` here, `redact` there) and the list/get routes in api/llm.py. Resolve as `"(not stored)" if ctx.redact else _truncate(ctx.stored_prompt if ctx.stored_prompt is not None else ctx.user, 20_000)`. The two visibility rules are compatible.

VERDICT: SHIP
