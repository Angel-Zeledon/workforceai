# Task 35 report: use-case template gallery

Branch feat/studio-v2-t35 (base 28bf2800). Status: DONE.

## What changed
- services/api/pycaret_server/use_case_templates.py: versioned registry (4 templates).
- services/api/pycaret_server/api/use_case_templates.py: GET /api/v1/use-case-templates; POST /api/v1/workspaces/{ws}/use-case-templates/{id}/use (201, returns project/data_source/dataset/pipeline_spec ids + template id/version). Workspace role guard: viewer/service_account get 403.
- api/sample_data.py: `_stage_quickstart` gained optional kwargs (target, steps, model_selection, names) so the template flow reuses the existing single-transaction quickstart (reuses data source, IntegrityError retry). Defaults unchanged.
- app.py: router mounted. No Alembic migration.
- Web: pages/UseCaseTemplates.tsx (+test), endpoints.ts `useCaseTemplatesApi`, route /workspaces/:wsId/use-cases, sidebar item "Use cases" (Lightbulb) in the Build group. Existing /templates page = saved experiment configs, so a separate page was created.

## Templates (sample -> target)
churn-prediction: employee -> left (classification; stand-in for customer churn); price-regression: diamond -> Price; fraud-risk: credit -> default (classification); customer-segmentation: jewellery (clustering, no target).

## Substitution
No bundled labelled fraud dataset, and the `anomaly` sample cannot be used: the engine catalogue has no anomaly models, so Pipeline Studio could not run it. Fraud/anomaly uses credit-default classification ("Fraud and risk detection").

## Tests
- test_use_case_templates.py: 7 passed (iterates all templates: sample exists, target in CSV header, model ids in catalogue, steps pass simulate_schema; list; use x4 verifying experiment task/target, steps, models; 404; viewer 403 with no side effects).
- test_quickstart_sample.py still passes (16 passed combined run).
- Web: typecheck clean, eslint clean on changed files, vitest UseCaseTemplates + Layout: 19 passed.
- ruff check + format clean.

## Release-notes text
ADDED: Use-case template gallery (Use cases page). Curated, versioned templates (churn prediction, price regression, fraud/risk, customer segmentation) on bundled samples; "Use this template" creates project, dataset and pipeline in one transaction and opens the Studio. API: GET /use-case-templates, POST /workspaces/{id}/use-case-templates/{template}/use.

## Concerns
- Clustering pipelines are created and validated, but I did not execute a clustering run end to end.
- Template datasets store only column names (no dtypes), as in quickstart, so dtype checks on steps are skipped until profiling.
- A npm advisory hook suggested a dependency review after `npm install`; no dependencies were added (lockfile install only).

## Fix round 1
1. Important: template renamed to id `credit-default`, title "Credit default risk", description "Predict which credit-card clients will default on their next payment." No fraud/stand-in wording left in templates, web or tests. (The earlier report text about a fraud substitution is superseded: the 4th use case is now credit default.)
2. Minor 2 (idempotency): documented in the route docstring that each call creates a new project; no Idempotency-Key (UI already disables the button while pending).
3. Minor 3: `_require_access` now runs before the workspace-exists 404.
4. Minor 4: invalidation limited to queries whose key contains the workspace id.
5. Minor 5: skeleton cards for the loading state.
6. Minor 6 skipped: options dataclass for `_stage_quickstart` is a refactor of shared code beyond a cheap fix.
7. Minor 7: added tests for repeat call, non-member 403 (incl. unknown workspace), 410 with no side effects.
Tests: template API 10 passed; gallery vitest 3 passed; typecheck, eslint, ruff clean.
