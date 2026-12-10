# Task NAVFIX report

Branch feat/studio-v2-navfix (worktree sv2-navfix).

Bug: sidebar items Resumen, Pipelines and Ejecuciones were buttons that opened the project switcher popover when no project could be resolved.

Fix
- `nav/stableNav.ts`: `resolveNavTarget` always returns a link. Order: URL project, remembered project of the workspace (skipped if no longer in the project list), the workspace's only project, else the workspace-wide page (Overview: projects page; Pipelines: /workspaces/:ws/pipelines; Runs: /workspaces/:ws/runs). The picker event and `onSelect` buttons were removed from Layout and ContextSwitcher. The switcher still opens from its own button.
- New pages `WorkspaceRuns` and `WorkspacePipelines` (project column and project filter, URL state, en+es). Routes added to App and the route registry (`workspace.runs`, `workspace.pipelines`).
- New API `GET /workspaces/{id}/runs` (paging, status, q, project_id), refactored from the project list into a shared helper; only projects the caller can read are included (same roles as the project lists). `ProjectRunItem` gains `project_id` and `project_name`. Pipelines use the existing per-project endpoint, fanned out client-side (no new endpoint).
- Server-side my-state holds per-project pipeline state only, not a last project, so the local nav memory is the "last project" source.

Tests: stableNav unit tests for each rule, Layout tests (links, no aria-haspopup, no popover opens, mobile tabs), API test `test_list_workspace_runs`.

Verification on final commit a5ca04d0 (HEAD of feat/studio-v2-navfix):
- vpsci2 ALL: tsc 0, eslint 0, 204 of 205 files passed, 1851 of 1852 tests passed. The one failure, `pipeline drafts > brings the draft from another device`, hit its 5 s timeout on the loaded VPS; it is not touched by this change and passed on rerun (PipelineStudio.drafts.test.tsx + Layout.test.tsx + stableNav.test.ts: 3 files, 50 tests, all passed).
- pytest: test_runs.py 8 passed, test_error_codes.py 7 passed.
- Not run on the final commit: a full pytest of the API suite (only the files above, which cover the one touched router and the error codes).

Not done: workspace-wide pipelines list is read-only (create/duplicate/delete stay in the project page); fan-out is one request per project.
