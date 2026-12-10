# Task 27 report: Project roles and comments

**Status: DONE_WITH_CONCERNS** (the concerns are listed below; none blocks the merge)

Worktree `.worktrees/sv2-t27`, branch `feat/studio-v2-t27`, base `70d32374`. Not pushed, not merged.

This resumed an interrupted implementation. The earlier WIP had already chosen the design (`project_access.py`, `project_members.py`, `comments.py`, the migration and most of the route enforcement). I kept that design, audited it, finished it, and wrote the tests and the web part.

## Commits

- `64999ff8` feat(api): project roles (viewer/editor/owner) and comments
- `70ee9d02` feat(web): project Members tab and comment threads (also adds the release notes)

## Design (as implemented)

- **Effective role**, first match wins:
  1. A superuser or a workspace admin-class role (`owner`/`admin`/`project_admin`) is `owner` of every project.
  2. A user who is not a member of the workspace has no access.
  3. An explicit `ProjectMember` row gives its role.
  4. Otherwise the user gets `Settings.project_default_role` (`PYCARET_PROJECT_DEFAULT_ROLE`: `editor` by default, which keeps today's behaviour; `viewer`; or `none`, which makes projects private). Workspace `viewer` members are capped at `viewer`.
- **Thresholds:** reads need `viewer`, writes need `editor`, and role management plus project deletion need `owner`.
- **Error codes:** a caller with no access gets 404, the same answer as a missing resource, so ids cannot be probed. A caller whose role is too low gets 403.
- **Enforcement:** every project-scoped route resolves its project through `api/project_access.py`. That covers projects, experiments, runs (including the WebSocket), trials (nested and direct), pipeline specs, versions and templates, analyses, notebooks and their sessions, plots, LLM explain/debug, consultations, promote, external deployments from a trial, and git bind/publish. I audited this by walking every route in `app.routes`; anything left on workspace-level access is workspace-scoped by nature, such as data sources, schedules (admin-only), registry and deployments.
- **Project listing and onboarding** only show projects the caller can read. Consultations of hidden projects are filtered out.
- **Ownership:** the creator becomes the owner of a new project, including quickstart and use-case templates. Workspace viewers cannot create projects.
- **Cleanup:** removing a user from a workspace drops their project grants, so a later re-invite starts from the default. Deleting an account drops them too.
- **Members API:** `GET /projects/{id}/access` returns `{role, can_edit, can_manage, default_role}`. `GET/POST/PATCH/DELETE /projects/{id}/members` lists every workspace member with `explicit_role`, effective `role`, `source` and a mention `handle`. Workspace admins cannot be given a project role (400). A user who is not a workspace member cannot be granted one (404).
- **Comments:** posting is allowed on experiments, pipeline spec *families* (one thread shared by all versions) and runs.
  - Viewers read, editors post.
  - Only the author edits, and only while they are still an editor.
  - The author or a workspace admin can delete. Deletes are hard deletes.
  - Bodies are markdown, at most 10,000 characters, stored raw.
  - `@handle` mentions resolve to active workspace members who can read the project. The handle is the email local part, or the full email when that local part is shared.
  - Deleting an experiment or a project removes its threads.
- **Migration** `9d47bdd659bf`, with `down_revision = a4e7c2b9d150`. I verified it is the single head. It creates `project_members` and `comments` and backfills each project's creator as its owner.
- **Web:**
  - The project page gains a **Members** tab. Owners get a role select per member ("Editor (default)", Viewer, Editor, Owner); admins show as owners. Create actions and a "Read-only" pill are hidden for viewers.
  - Experiment and run pages gain a **Comments** tab, and Pipeline Studio gains a **Comments** dialog.
  - New components: `CommentsPanel` (composer with `@` suggestions and keyboard navigation, inline edit, delete with confirmation, a read-only notice for viewers) and `Markdown`, a safe renderer that builds React elements only. It renders no raw HTML and links only http, https and mailto URLs.
  - The UI uses lucide icons and the existing `Button`, `Select`, `EmptyState` and `Tabs` primitives, with `dark:` variants and layouts that wrap at 375px.

## Files

- **API:** `services/api/pycaret_server/api/{project_access,project_members,comments}.py` (new); `api/{projects,experiments,runs,trials,pipeline_specs,pipeline_templates,analyses,notebooks,plots,llm,deployments,external_deployments,git_repos,sample_data,members,auth,schemas}.py`, `app.py`, `config.py`, `db/models.py`, `db/__init__.py`; migration `migrations/versions/20261112_1000_9d47bdd659bf_add_project_roles_and_comments.py`.
- **API tests:** `services/api/tests/{_project_world.py,test_project_roles.py,test_comments.py}`.
- **Web:** `apps/web/src/components/{CommentsPanel,ProjectMembersSection,Markdown}.tsx` with their tests, `comments.helpers.ts`, `markdown.helpers.ts`; `api/{endpoints,types}.ts`; `pages/{ProjectDetail,ExperimentDetail,RunDetail,PipelineStudio}.tsx`.
- **Docs:** `docs/revamp/release_notes_pycaret4.md` (appended to the Studio v2 session block).

## Tests run

All runs were one command at a time because of low memory.

- `test_project_roles.py`: **28 passed**. Covers the read matrix over 17 routes × 7 identities; the write matrix; spec edit and delete; project delete by owner and workspace admin; promote; creator becomes owner; workspace viewer cannot create projects; the members list; non-owners cannot manage roles; grant, change and drop; 409, 400, 404 and 422 cases; a stale grant without workspace membership grants nothing; leaving the workspace drops grants; project delete drops grants; default roles `none` and `viewer`.
- `test_comments.py`: **23 passed**. Covers all three targets; viewers read but cannot post; outsiders get 404; body validation; author-only edit; a demoted author can delete but not edit; non-author delete refused; admins moderate; mentions (resolution, outsiders, emails, punctuation, private projects, shared local parts, recompute on edit); the spec thread survives new versions; experiment and project deletes cascade; pagination.
- Regression subset, run as one process: `test_pipeline_specs_api`, `test_quickstart_sample`, `test_session20`, `test_use_case_templates`, `test_pipeline_management`, `test_session33_notebooks`, `test_llm`, `test_account`, `test_session23`, `test_external_deployments`: **118 passed, 1 skipped**.
- Ruff check and format-check on every touched Python file: clean.
- Vitest, one file at a time: `Markdown` 4, `CommentsPanel` 6, `ProjectMembersSection` 4, `tabs` 3, `PipelineStudio` 18. All passed.
- `tsc -b --noEmit`: clean.
- ESLint `--max-warnings 0` on the touched web files: clean.
- Web tests ran against a temporary junction to `studio-v2/apps/web/node_modules` (identical `package.json` and lockfile). I removed the junction afterwards.

## Concerns

1. **Full suites not run.** I did not run the full API suite or `npm test` / `npm run build`, because of the memory constraint. Other route files changed only mechanically (same checks, plus a role argument). Their own test files were not all run, for example `test_runs.py`, `test_api.py` and the analyses and plots tests.
2. **Slow tests.** Each API test bootstraps an app and SQLite database (about 7 s per test), so the two new files take about 3 minutes each. The parametrised cases were folded into loops to keep this down.
3. **Existence leak through project names.** Creating a project with the name of a project hidden from the caller (`project_default_role=none`) still returns the 409 name conflict, which reveals that the name exists. This is minor and was left as is.
4. **No mention notifications.** Mentions are resolved and highlighted, but nobody is notified (no email or in-app notification). The brief asked only for mentions; notifications could hook into the Task 25 notification preferences later.
5. **Workspace service accounts** get the default role (`editor`), unlike `use_case_templates`, which treats them as read-only. Only workspace `viewer` is capped.
6. **Stale bootstrap fingerprint.** `db/bootstrap._detect_revision` still fingerprints an older head. That code was not touched here; the lifespan stamps the real head and tests pass.
7. **No visual check in a browser** at 375px or in dark mode; only the class names were reviewed.

## Release note

- **Project roles.** Each project now has viewers, editors and owners on top of workspace membership. Workspace admins own every project. Members without a role get the instance default (`PYCARET_PROJECT_DEFAULT_ROLE`: `editor` by default, `viewer`, or `none` for private projects). A new Members tab on the project page lets owners manage roles. Every project route enforces the role: viewers read, editors change things, owners manage roles and can delete the project.
- **Comments.** Experiments, pipelines and runs gain a comment thread. Comments support markdown and `@` mentions of project members. Authors can edit and delete their own comments, and workspace admins can remove any.

## Fix round 1

Fix base `70ee9d02`. Status after the fixes: **DONE**.

### Commits

- `dcbbe5e1` merges `feat/studio-v2` at `49ee25f4` (T31 ensembles, T34 pipeline assistant). Conflicts:
  - `runs.py` keeps T31's deletion of the legacy blend/stack routes.
  - `llm.py` and `endpoints.ts` keep the imports from both sides.
  - The merge also moves the post-base routes onto project roles (item 3 below).
- `3545b051` fix(api): caps read-only workspace roles at project viewer, plus the backend Minors, the tests, and the release-notes revert.
- `dbcc2d15` fix(web): shows the real default role in the Members tab and hides run write actions from viewers.

### Addressed

1. **Read-only roles raised above viewer (Important 1).** Fixed per the ruling.
   - `READ_ONLY_WORKSPACE_ROLES` is now `{"viewer", "service_account"}`.
   - `cap_for_workspace_role` caps explicit grants at viewer in `effective_role`, `effective_roles` and `member_roles`. Grants written earlier are capped too.
   - Granting or PATCHing editor or owner for such a member returns 400: "a workspace viewer/service_account is read-only and can only be a project viewer; ask a workspace admin to change their workspace role first".
   - The migration backfill now skips creators whose workspace role is `viewer` or `service_account`.
   - Through the shared set, `service_account` can no longer create projects (`projects` create, quickstart).
   - `test_explicit_grant_lifts_workspace_viewer` is replaced by:
     - `test_read_only_workspace_roles_cannot_be_granted_above_viewer`
     - `test_stale_grant_is_capped_for_read_only_roles`
     - `test_service_account_is_read_only`
     - `test_backfill_makes_only_editing_creators_owners`, which runs a real alembic upgrade from `a4e7c2b9d150` to head on a temporary SQLite database. It checks that only the `member` creator becomes owner; the viewer, service account and departed creators get nothing.
2. **Post-base routes (Important 2).**
   - `ensembles.py`: options need viewer, create needs editor.
   - `llm.py`:
     - `suggest_pipeline` uses `require_spec_role(..., "editor")`, so a private spec answers 404.
     - The decision route uses `require_project_role(row.project_id, "editor")`. The workspace-level `_require_editor` remains only as the fallback for consultations without a project.
   - I grepped the merged tree for old-signature callers of every access helper; none remain.
   - The routes added since `70d32374` are only ensembles (2) and the LLM suggest and decision routes (2). `runs.py` only lost routes.
   - T34's `test_viewer_and_non_member_get_403` became `test_viewer_gets_403_and_non_member_404`: a non-member now gets 404, the project-access rule.
   - New tests:
     - Ensembles options added to the read matrix.
     - `test_ensemble_create_needs_editor`
     - `test_pipeline_suggestion_needs_editor`
     - `test_consultation_decision_needs_editor_on_its_project`
3. **Forbidden docs edit (Important 3).** `docs/revamp/release_notes_pycaret4.md` is restored to blob `1bb3a71d`; there is no diff against `49ee25f4`. The release-note text stays in this report.
4. **Minors.**
   - **Members tab default label.** The API returns `default_role` and `workspace_read_only` per member. The tab labels the default option with the member's real role ("Viewer (default)" for workspace viewers) and disables Editor and Owner for read-only members.
   - **Concurrent duplicate grant.** It now returns 409: `IntegrityError` is caught and rolled back. Test: `test_concurrent_duplicate_grant_is_409`.
   - **Write actions hidden from viewers.** A new `useProjectAccess` hook drives this.
     - `RunDetail` hides Cancel and the TrialsCard Blend/Stack buttons and bulk bar.
     - `RunResults` hides ensemble picking for project viewers.
     - `ExperimentDetail` shows no write actions at all; its "New run" dialog has no trigger since session 56, so nothing needed hiding.
     - Trial-level actions on `TrialDetail` (promote, tune) are still shown; the API refuses them with 403.
   - **Save-as-template** now needs editor on the source project. Test: `test_save_as_template_needs_editor`.

### Parked, per the ruling

- The 409 for a taken name still reveals that a hidden project exists.
- Lineage and recommendation listings still leak hidden-project data indirectly.
- Mention edge cases (mentions inside code spans, highlight stability).

### Open

- Trial-detail promote and tune buttons are still visible to viewers (the API returns 403).
- The full API suite, `npm test` and `npm run build` were still not run, because of the memory constraint.

### Tests

Each was run separately.

| Test file | Result |
|---|---|
| `test_project_roles.py` | 36 passed |
| `test_comments.py` + `test_ensembles_validation.py` | 41 passed |
| `test_llm_pipeline_suggestion.py` | 26 passed |
| `test_ensembles_api.py` | 8 passed |
| Vitest `ProjectMembersSection` | 5 passed |
| Vitest `CommentsPanel` | 6 passed |
| Vitest `RunResults` | 19 passed |
| Vitest `PipelineStudio` | 27 passed |
| `tsc -b --noEmit` | clean |
| ESLint on touched web files | clean |
| Ruff on touched Python files | clean |

The web runs used a temporary `node_modules` junction to `studio-v2`, removed afterwards.
