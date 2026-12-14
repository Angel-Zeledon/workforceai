# Task 34 review: Pipeline assistant (LLM, advisory)

Base `ac7fbb2b`, head `4562f574`, branch `feat/studio-v2-t34`. I read the diff
(1891 lines) in three passes. I made no changes and ran no tests: no specific
doubt needed a run, and the memory budget is tight.

### Spec Compliance
- ✅ Spec compliant (functional scope). Each brief item is present:
  - "Suggest a pipeline" button on the Transforms step: `PipelineStudio.tsx:555-568`, `PipelineAssistantPanel.tsx:580-587`.
  - Goes through the existing `LLMRouter`: `api/llm.py:1063-1069` (`get_router().consult`); no direct provider import.
  - Sends the profile, not rows: `pipeline_suggestion.py:1211-1230` whitelists its fields. Sample rows, top values and histograms are left out. See Important #1 for numeric min/max.
  - Persisted as an `LLMConsultation`, type `pipeline_recommendation`. The row carries `suggested_config_json`, `reasoning_summary` and `risk_flags`; `generated_config_json` is the validated `{steps, algorithms}` (router `response_json=advice.model_dump()` after the postprocess hook, `router.py:1477-1485`).
  - Shown as an added / removed / unchanged diff with Accept and Reject: `PipelineAssistantPanel.tsx:645-725`, `PipelineAssistant.helpers.ts:98-133`.
  - Hidden when no provider is configured: `PipelineAssistantPanel.tsx:541-542`. `GET /llm/settings` only needs `_require_access`, not admin (I checked `api/llm.py:124-139`), so non-admin editors also see the panel.
  - Never executes anything: Accept only calls `setSteps` / `setModelSelection` (`PipelineStudio.tsx:884-889`). The server writes nothing to the spec (test `test_suggest_pipeline_persists_validated_consultation` checks the version and steps are unchanged; the web test checks `updateSpecMock` and `executeSpecMock` are not called).
  - Tests use the fake provider: `test_llm_pipeline_suggestion.py` (`register_fake_for_tests(canned_response=CANNED)`).
- ❌ Extra (forbidden by the controller ruling): the implementer edited `docs/revamp/release_notes_pycaret4.md` (diff lines 912-921). See Important #2.
- Extra (beyond the brief, acceptable): the `POST /llm/consultations/{id}/decision` audit endpoint. Its design issues are in Minor #2.
- ⚠️ Cannot verify from the diff:
  - `npm run build` and the full web lint were not run (the report says so).
  - Dark mode and the 375px layout were not checked visually. The classes do include `dark:` variants, the header uses `min-w-0 flex-1`, and the action row uses `flex-wrap`.
  - The test counts (API 14 / 9 / 6, web 10 / 27 / 1) are the implementer's claims. I did not re-run them.

### Strengths
- The LLM output is treated as untrusted, and the validation is thorough. `sanitize_suggestion` (`pipeline_suggestion.py:1276-1417`) does all of the following:
  - It whitelists step kinds against `list_steps()`, columns against the profile, and drops the target column.
  - It checks params against the step `param_schema` through `_check_value`.
  - It runs the real `simulate_schema` with column kinds, so a wrong dtype or an already-consumed column drops that step.
  - It checks algorithm ids against `model_card`, and params and tuning through `validate_model_selection`.
  - It dedupes and caps the lists, and gives every step a fresh server-side id. Every drop becomes a bounded risk flag (`[:60]` / `[:120]`, at most 30 flags).
- The output is safe against injection-shaped content:
  - Garbage input (`None`, a string, a list, wrongly typed fields) is covered by `test_sanitize_never_raises_on_garbage`.
  - Any unexpected exception in the hook is contained by the router guard (`router.py:1477-1485`), so the call cannot crash and nothing unvalidated is persisted.
  - LLM-supplied text reaches the browser only as React text nodes, never as HTML.
- The postprocess hook also fixes an older weakness. When `LLMAdvice.model_validate` fails, the router used to persist `dict(raw)` unvalidated as `suggested_config_json`. For this consultation the hook now sanitizes it first.
- The `ConsultationFailed(RuntimeError)` change is backward-compatible. I checked every `.consult(` caller: all six are in `api/llm.py` (lines 306, 366, 452, 524, 583, 662). Each catches `NoLLMConfigured` first and then `RuntimeError`, so all of them still return 502. No caller exists outside `api/llm.py`.
- Authorization is scoped to the workspace on both routes:
  - `suggest_pipeline` resolves spec, then experiment, then project, then `proj.workspace_id`, and calls `_require_editor`. `dataset_profile` adds its own `_require_profile_access` check.
  - `record_decision` uses `row.workspace_id`.
  - `_require_access` raises 403 for non-members (checked `workspaces.py:105-120`), so a caller from another workspace cannot reach either the spec or the consultation id.
- Accept is local only. It keeps the block id of an identical current step and preserves `n_select` / `sort` through `selectionFromEntries`. The page then shows "unsaved changes"; Save and Execute stay manual.
- The tests check real behaviour: the spec is unchanged, the persisted prompt holds no cell values, the audited provider error comes back, Accept performs no PATCH or execute, and the panel is hidden without a key.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **Numeric `min`/`max` send single-record values to the LLM. For ID-like numeric columns these are literal identifiers.**
   - Where: `services/api/pycaret_server/llm/consultations/pipeline_suggestion.py:1225-1228` (diff lines).
   - What: `profile_columns` adds `stats.min` and `stats.max` for every `kind == "numeric"` column, including columns the profile already marks `is_id_like`. For an integer account number, phone number, national ID or customer id, min and max are two real cell values. For something like salary, max is one person's exact value.
   - Why it matters: this breaks the stated privacy contract ("never ... sample values"), which is repeated in the module docstring, the InfoTooltip and the release-note text. The data goes to a third-party provider. The privacy test (`test_build_prompt_carries_profile_only_no_values`) only checks `top_values`, `histogram` and `sample`, so this gap goes unnoticed.
   - Fix:
     - Drop `stats` entirely when `is_id_like` is true.
     - Preferably also drop `min`/`max` for every column and keep `mean`/`std`/`skew`. If range matters, send a coarse order of magnitude instead.
     - Add a test asserting that an ID-like numeric column's extreme values do not appear in the prompt.
2. **The implementer edited `docs/revamp/release_notes_pycaret4.md` (controller-ruling violation).**
   - Where: `docs/revamp/release_notes_pycaret4.md:920-921` (diff lines 912-921).
   - What: two `ADDED` lines were appended under the Studio v2 session block. The binding ruling is that implementers do not edit `docs/revamp/*`; release-note text goes in the report, which this report also does.
   - Fix: revert the hunk. The controller has said it will revert it at merge. Recorded here as instructed.

#### Minor (Nice to Have)
1. **The error contract differs from the other consultation endpoints (200 with error here, 502 elsewhere).**
   - Where: `services/api/pycaret_server/api/llm.py:1067-1068`.
   - What and why: this endpoint returns 200 with `error` set when the provider fails, while all six older endpoints return 502. The choice is deliberate, documented in the docstring and the report, and the UI handles both shapes (`PipelineAssistantPanel.tsx:598-616`). It is still an inconsistent API contract: a generic client or monitor that looks only at status codes will count a provider outage as a success.
   - Severity: kept as Minor, because the row is audited and the only consumer handles it.
   - Fix: either return 502 with the row in the detail body, or record this as a convention for new consultation routes and plan to align the old ones.
2. **The decision is stored in `response_json`, the LLM's own response record, and it is unrestricted.**
   - Where: `services/api/pycaret_server/api/llm.py:1072-1093`.
   - What:
     - The user decision is written into the audited LLM envelope, so the "what the model said" record now also holds "what the user did".
     - It can be overwritten repeatedly: last write wins and earlier decisions are lost.
     - It is accepted for any consultation type, for example stamping `accepted` on a `deployment_review` or a failed (`error`) row.
   - Severity: no reader breaks today. `LLMAdvice` is not re-validated from `response_json`, and the TS type ignores the key. Audit integrity is weak, though, so I rate it Minor here; it should be a decision item for the controller.
   - Fix:
     - Restrict the route to `type == "pipeline_recommendation"` and `error is None`.
     - Reject a second decision with 409, or append decisions to a list.
     - Longer term, use a dedicated column.
3. **Free-form step param kinds go through unchecked.**
   - Where: `pipeline_suggestion.py:1339-1349` relies on `_check_value`, which "accepts anything" for kinds other than ENUM / INT / FLOAT / BOOL (checked `api/model_selection.py:49-71`).
   - What: the step params affected are `imputation.fill_value` (STRING), `datetime_features.parts` (LIST) and the structural `mapping` (UNKNOWN). The LLM can put any JSON value in them (for example an object as `fill_value`, or a rename `mapping` naming the target). These are only applied to local state and are shown in the diff, and save-time validation uses the same function.
   - Fix: add type checks for STRING, LIST and mapping in the sanitizer, or in `_check_value` itself so both paths benefit.
4. **A suggested step with no `columns` is kept silently as a no-op.**
   - Where: `pipeline_suggestion.py:1317-1332`.
   - What: when `raw_cols` is empty, the step survives without a flag. The compiler builds `ColumnTransformer([(id, t, [])])`, which does nothing (checked `steps/compiler.py:134-146`), so the diff shows an "Added" step with no effect.
   - Fix: drop such steps and flag them `step_dropped_no_columns`.
5. **Column names go to the LLM unbounded.**
   - Where: `pipeline_suggestion.py:1216`.
   - What: column names are inherent to the profile, but they can themselves be data (wide or pivoted tables whose headers are emails or ids) and they can carry prompt-injection text. There is no length cap and no note about this in the privacy tooltip.
   - Fix: cap each name in the prompt (for example 120 characters) while validating against the full names. Mention in the InfoTooltip that column names are sent.
6. **No authorization tests for the new routes.**
   - Where: `services/api/tests/test_llm_pipeline_suggestion.py`.
   - What: the authorization code is correct by inspection, but nothing tests a `viewer` getting 403 or a non-member getting 403 on `suggest-pipeline` and `consultations/{id}/decision`.
   - Fix: add both cases.
7. **Layering and convention gaps.**
   - Where: `pipeline_suggestion.py:1125` / `1131`, `api/llm.py:997-1003`, `api/llm.py:1019-1020` / `1042`.
   - What:
     - The LLM consultation module imports `fastapi.HTTPException` and the private `api.model_selection._check_value`; the LLM layer now depends on the HTTP layer's internals.
     - `_EDIT_ROLES` is the third copy of the same set, alongside `connections.SQL_RUN_ROLES` and `use_case_templates._WRITE_ROLES`.
     - `_require_editor(user, ...)` and `make_postprocess` lack type hints, which AGENTS.md requires on new code.
     - `suggest_pipeline` calls the private `pipeline_specs._data_source_ids` and the route function `data_sources.dataset_profile` directly.
   - Fix: extract a shared editor-role constant and a non-HTTP validator, and add the annotations.
8. **The module docstring is stale.**
   - Where: `services/api/pycaret_server/api/llm.py:6` area.
   - What: the docstring still says "Six endpoints" after this task added two more.

### Assessment
**Task quality:** Needs fixes

**Reasoning:** The feature is complete, advisory-only, well validated against the real catalogues, robust to hostile output, and correctly scoped to the workspace. However, the profile sends numeric min/max, which are real cell values and literal identifiers for ID-like columns. That contradicts the privacy contract the task promises (Important #1). The forbidden `docs/revamp` edit (Important #2) also needs reverting.
