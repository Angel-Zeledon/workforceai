# task-pol-g2 report (branch feat/studio-v2-polg2)

All items fixed; NAVSTABLE sidebar untouched (ContextSwitcher edits are additive inside the menu only).

| Item | Status | What changed |
|---|---|---|
| G2-1 | fixed | `WorkspaceDetail` and `ProjectDetail` render a new in-shell `ResourceLoadError` (title, localized API error, "Back to workspaces/projects", Retry) when the get fails; `project.error` added to `loadError`. No endless "Cargando". |
| G2-2 | fixed | API: `PATCH /workspaces/{id}` (admin) and `PATCH /workspaces/{id}/projects/{id}` (project owner; workspace admins count as owners). Web: Settings > General "Renombrar y eliminar" (`WorkspaceDangerZone`: rename dialog, typed-name delete dialog, redirect to /workspaces); project overflow "Renombrar / Eliminar proyecto" for owners; workspace page overflow links to it for admins. New shared `RenameDialog`, `TypedConfirmDialog`. |
| G2-3 | fixed | Viewers (read-only roles) no longer see "Nuevo proyecto", "Empezar desde un caso de uso", the checklist/sample button, or the switcher's "New project"; they get a read-only empty state. `?new=project` ignored for viewers. |
| G2-4 | fixed | Chose auto-suffix (no migration, keeps the DB unique constraint that signup and demo code rely on): a name only taken by someone else's workspace becomes "Name (2)" with no error and no leak; a duplicate among the caller's own workspaces is still 409 `workspace_name_already_exists`. Same rule on rename. |
| G2-5 | fixed | Invite success `role="status"`, `inviteHint` (existing accounts only), remove and self-demotion use a Dialog (no window.confirm), both member query keys invalidated. |
| G2-6 | fixed | Switcher shows "No se pudo cargar la lista." + Retry for projects and workspaces failures. |
| G2-7 | fixed | New project/workspace dialogs `reset()` the mutation on close; after create navigate to the new project/workspace. |
| G2-8 | fixed | Workspaces and projects lists ordered `created_at desc, id`. |
| G2-9 | fixed | `usagePlan.plans.*` and `usagePlan.status.*` (unknown values fall back to the raw string). `price_label` is operator-configured text, left as is. |
| G2-10 | fixed | thead has dark variant. |
| G2-11 | fixed | Spanish search keywords on all routes/settings/hubs; action commands (New project, toggle theme, switch language, sign out); fuzzy ranking now prefers literal substrings (otherwise extra keywords broke "drift" -> Deployments). |

## i18n
en+es added in workspaces (detail/project/danger), nav (context.loadError, palette.*), common (typedConfirm), admin (workspaceMembers.*), settings (usagePlan.plans/status).

## Error codes
No new codes. Reused `workspace_name_already_exists`, `project_name_already_exists` (project rename clash).

## Tests
- API `services/api/tests/test_workspace_lifecycle.py` (9, pass): clash/suffix/no-leak, own duplicate 409, order, rename/delete roles, project rename clash.
- Web: `pages/workspaceLifecycle.test.tsx` (13), `components/CommandPalette.actions.test.ts`, 3 new cases in `pages/WorkspaceMembers.test.tsx`. Existing workspaces.i18n, WorkspaceSettings, UsagePlan, GetStartedChecklist, CommandPalette tests pass.
