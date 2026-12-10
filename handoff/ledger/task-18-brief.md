## Task 18: Pipeline management — duplicate, delete, templates

**Do:** Gap analysis Tier 3 item 10: `POST /pipeline-specs/{id}/clone`
(optionally onto another dataset of the same task, re-validating column
references), `DELETE /pipeline-specs/{id}` (soft-delete the family; runs keep
their snapshots), pipeline templates (save steps + model selection without a
dataset; create a pipeline from a template). Buttons and a templates gallery
on `PipelineStudioList.tsx` in the new style. Tests.
**Depends on:** Tasks 2, 3.

---

# Future blocks (owner approved 2026-11-11: "dale con eso de una vez")

Shared rule for every task below: anything that needs an external account or
secret (Stripe, OAuth client ids, SMTP) is built **config-driven and disabled
when unconfigured** — no secret in code, `.env.example` documents the
variables, the UI hides the feature when the server reports it disabled. New
dependencies go behind optional extras where possible, with ADR text in the
report. Release-notes text goes in the report (do not edit docs/revamp).

