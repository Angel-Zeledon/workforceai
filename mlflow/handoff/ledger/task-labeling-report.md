# Report: WAVE11-LABELING

Branch `feat/studio-v2-labeling` (worktree sv2-labeling). New dependencies: none.

Built: backend (core, service, router, models, migration a7d3e9c1b5f2, caps, annotator role, error codes en/es), pytest `services/api/tests/test_labeling.py`, SDK `client.labeling` + test, MCP tools `list_labeling_projects` / `get_labeling_progress` + test + docs line, web (api, helpers + vitest, list and project pages with work queue, review, progress, setup; routes; i18n en/es; 5 HelpTips), docs en/es, release note, design note.

NOT RUN: no pytest, vitest, tsc or VPS run (owner decision: tests at the end). Only static checks: ast.parse, json.load, control characters, single alembic head.

Unverified / risks: whole feature never executed; some test expectations (applied/skipped counts, retrained flag, image blob fetch path) are written from the code and may need adjusting. No page-level vitest and no image-project pytest. The annotator role is not a hard lockdown of other workspace read endpoints.

Annotator hardening (controller request, cap 2,000 approved): enforced centrally in services/api/pycaret_server/auth/annotator_policy.py, called from the shared auth dependency (get_current_user_allow_unverified and the bearer-key variant, JWT and API key paths). An annotator-only account (every membership is annotator), or anyone on a /workspaces/{workspace_id}/... route of a workspace where they are annotator, gets 403 annotator_access_only outside an allow-list: /api/v1/labeling/*, /api/v1/auth/*, GET /api/v1/workspaces, GET /api/v1/workspaces/{id}/labeling/projects. Test: test_labeling.py walks the app route table and asserts 403 on every non-allowed authenticated route (plus allow-list, positive and mixed-membership tests). Second layer (controller follow-up): the per-resource checks also refuse annotators, so a user who is annotator in A and member in B gets 403 annotator_access_only on A's resources by id (data source, run, experiment, deployment) and normal access on B's. Done in the shared checks: workspaces._require_access (new allow_annotator flag, used only by the labeling project list), project_access._check / trial fallback (403), effective_role / effective_roles / visible_project_ids (annotator = no project access even with an explicit grant), agent_tools._member_workspaces (annotator excluded). Tests: services/api/tests/test_annotator_resources.py. Other direct WorkspaceMember queries (sharing, schedules, monitoring, digests, SSO) are internal or notification paths and were not changed. Not run.

Owner decisions: none pending.
