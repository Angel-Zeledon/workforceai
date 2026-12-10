## Task 2: API — per-algorithm hyperparameters in a pipeline's model selection

**Context.** `PipelineSpec.model_selection_json` is today
`{mode: 'single'|'compare', model_id?, include?, n_select?, sort?}`.
`execute_pipeline_spec` (`services/api/pycaret_server/api/pipeline_specs.py:~327`)
maps it to `RunCreate(plan="compare"|"create", plan_params=…)`.
`dispatch_run` (`services/api/pycaret_server/runs/dispatch.py`) decomposes a
compare into **one Trial-Job per model**; each job calls
`execute_plan(exp, "create", model_id=…, plan_params=…)` →
`exp.create_model(model_id, **params)` (`runs/plans.py:57`), so estimator
kwargs placed in a trial's `plan_params` reach the estimator.

**Do:**
1. Extend the model-selection shape with an optional
   `models: list[{"id": str, "mode": "auto"|"manual", "params": dict}]`.
   When `models` is present and non-empty it is authoritative: execute as
   `plan="compare"` with include = the ids in order, plus
   `plan_params["model_params"] = {id: params}` carrying only `manual`
   entries' params. Old shapes keep working unchanged.
2. In `dispatch.py` `_spawn_trials`: add `"model_params"` to the compare-only
   keys stripped from the shared trial plan params, and merge
   `model_params.get(t.model_id, {})` into **that trial's** job payload
   `plan_params`. A trial for a model without manual params gets none.
3. Validation at spec create/update **and** execute: for each manual entry,
   fetch the catalogue card (`pycaret.api.catalogue.model_card`) for the
   experiment's task; 422 if the model id is unknown, a param name is not in
   the card, an `enum` value is not in `choices` (allow `None` when the default
   is `None`), an `int` value is not an integer, a numeric value is not a
   number, or a `bool` is not a bool. Range bounds are **not** enforced (the
   catalogue's min/max are search-space hints, not hard limits). Error detail
   names the model and parameter.
4. Tests (`services/api/tests/test_pipeline_specs*.py` style): old shapes
   unchanged; `models` with two entries (one manual `{"n_estimators": 50}`
   for `rf`, one auto `lr`) creates two trials whose job payloads carry
   respectively `{"n_estimators": 50}` and no `n_estimators`; each 422 case
   above; one end-to-end execute with the in-process/sync runner if the suite
   has one, asserting the `rf` trial's stored `params` contain
   `n_estimators == 50`.
5. Web types only: add `ModelSelectionEntry` and `models?: ModelSelectionEntry[]`
   to `ModelSelection` in `apps/web/src/api/types.ts`, plus
   `family: string` and `hyperparameters` typing on `ModelCard` if missing, and
   `describeApi.model(task, id)` in `endpoints.ts`.
6. Release-notes entry.

**Depends on:** Task 1.

---

