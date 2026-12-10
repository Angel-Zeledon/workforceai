# Task 27 review: Project roles and comments

Base `70d32374`, head `70ee9d02`, branch `feat/studio-v2-t27`, worktree `.worktrees/sv2-t27`.

The diff is 5129 lines. I read it in eight passes:
1. `project_access`, `project_members`
2. `comments`
3. `Markdown` and its helpers
4. `CommentsPanel`, `ProjectMembersSection`
5. `projects`, `experiments`, `runs`, `trials`, `sample_data`, `schemas`
6. The remaining route files and the migration
7. The tests
8. The web pages and the docs edit

I made no changes and ran no tests. Every doubt was settled by reading code. I made targeted checks outside the diff, each named below.

### Spec Compliance
- ✅ The functional scope is met at the branch base. Each brief item is present:
  - **Roles layered on workspace membership.** Viewer, editor and owner come from `project_access.effective_role` (`project_access.py:84-99`). A superuser or an `ADMIN_ROLES` member is owner. A non-member gets nothing. Next comes an explicit row, then the default.
  - **Enforcement on project routes.** All of these go through `require_*_role`: projects, experiments, runs (WebSocket included, `runs.py` ws hunk), trials (nested and direct), specs, analyses, notebooks and sessions, plots, LLM explain/debug and consultations, promote, external deployments from a trial, and git bind/publish.
  - **Members tab.** `ProjectMembersSection.tsx`, mounted in `ProjectDetail.tsx`.
  - **Comments.** Markdown with mentions on experiments, spec families and runs. Edit and delete are limited to the author (`comments.py`).
  - **Permission tests.** `test_project_roles.py` and `test_comments.py`.
- ❌ Extra, forbidden by the controller ruling: the implementer edited `docs/revamp/release_notes_pycaret4.md:54-61`. See Important #3.
- ❌ Misunderstood or contradicted: workspace read-only roles can be raised above viewer. See Important #1.
- ⚠️ Cannot verify from the diff:
  - The full API suite, `npm test` and `npm run build` were not run (report concern 1). The routes changed "mechanically" in `test_runs.py`, `test_api.py` and the analyses and plots suites were not exercised.
  - Light/dark mode and 375px were not checked visually. The `dark:` variants and `flex-wrap`/`w-full sm:w-auto` classes are present.
  - The test counts (28, 23, 118+1 skipped, and the vitest numbers) are the implementer's claims.
  - The migration is never run by the tests. `_project_world` uses `Base.metadata.create_all`. I checked the chain by reading it (see Strengths).

### Strengths
- **One authorization module, with consistent semantics.**
  - Reads need viewer, writes need editor, and role management and project deletion need owner.
  - No access gives 404, so ids cannot be probed. A role that is too low gives 403. The `not_found` messages are per resource.
  - The batch `effective_roles` and `visible_project_ids` avoid N+1 queries on list and onboarding.
- **Route coverage at the base is thorough. I checked it router by router against `app.py:170-221`.**
  - `projects`: list filters to readable projects, get needs viewer, delete needs owner. Create blocks workspace viewers.
  - `experiments`: list and get need viewer. Create and delete need editor, and delete also deletes its threads.
  - `runs`: submit, cancel, promote, unpromote, tune, ensemble, blend, stack and patch need editor. Get, list, events, wait, download, export, predict, cv, cohorts and the WebSocket need viewer. `export_trial` now checks access before validating the format, so a format probe no longer gets in ahead of the access check.
  - `trials`: the direct get and explain need viewer. Patch and delete need editor. Trials without a project fall back to the workspace default.
  - `pipeline_specs`: list, get, versions and validate need viewer. Create, update, execute, clone and delete need editor. The versions route returns `[]` for a hidden family, so it does not leak that the family exists. A new check rejects a dataset from another workspace on create.
  - `pipeline_templates`: create-pipeline needs editor on the target project. Save-as-template needs viewer (Minor #3).
  - `analyses` and `notebooks`: every route by id resolves `project_id`, and sessions resolve through their notebook.
  - `plots`: trial and run plots need viewer. The EDA plot gains the workspace check it was missing before. That was a pre-existing hole: `render_eda_plot` had no access check at all.
  - `llm`: explain-run and debug-run need viewer. Consultations are filtered by `visible_project_ids`. `get_consultation` re-checks the project. I confirmed both consult call sites record `project_id` (`llm.py:422`, `llm.py:484`), so the filter is effective.
  - `deployments.promote_run`, `external_deployments.create` and `git_repos` publish/bind: guarded. Bind answers a uniform 400, so it is not an oracle.
  - `sample_data`: quickstart blocks viewers and makes the creator owner. Onboarding counts only visible projects.
  - Workspace-scoped by nature, and I checked for project ids: `data_sources`, `connections`, `registry`, `deployments`, `drift`, `batch_predictions`, `schedules` (admin-only), `governance`, `audit`, `recommendations`, `use_case_templates` (uses `_stage_quickstart`, so the creator becomes owner).
- **Privilege-escalation checks that pass.**
  - An editor cannot grant themselves anything: every members mutation needs owner (`project_members.py:175,198,215`).
  - An owner cannot give a workspace admin or superuser a role (400, `project_members.py:127`).
  - The last explicit owner can be removed or can demote themselves, but the project is never orphaned, because workspace admins are always owners.
  - A stale grant without workspace membership grants nothing (tested).
  - Leaving the workspace drops grants (`members.py:244-246`), and so does deleting the account (`auth.py` hunk).
- **Comment authorization is correct.**
  - Edit needs the author and current editor role. Delete needs the author (any access) or a workspace admin.
  - `PATCH` and `DELETE /comments/{id}` resolve the project from the stored row and answer 404 for missing and for no-access alike.
  - Comments are always created with the `project_id` derived from the target, so cross-project ids are impossible.
  - Deleting an experiment removes the threads of the experiment, its runs and its spec families (`comments.py` `delete_comments_for_experiment`). Deleting a project removes them through the ORM cascade (`models.py` `Project.comments`). Both are tested.
- **Mentions resolve only to active members who can read the project.** `comments.py:115-130` filters `role is not None and u.is_active`. This is tested under `none`.
- **The markdown renderer is safe.** It builds only React elements and never uses `dangerouslySetInnerHTML`.
  - Raw HTML renders as text.
  - Links require `^(https?://|mailto:)`, so `javascript:` and `data:` fall back to literal text. Bare URLs only match `https?://`.
  - Link labels are not re-parsed, so links cannot nest.
  - `target="_blank"` comes with `rel="noopener noreferrer"`.
  - Neither the inline regex nor the server `_MENTION_RE` backtracks catastrophically: the alternations are disjoint by `.` and `@`.
- **The migration is correct.**
  - `down_revision = "a4e7c2b9d150"`. I checked: it is the only child of `a4e7c2b9d150` on the branch, and `a4e7c2b9d150` has no child on `studio-v2` HEAD, so there is a single head after the merge.
  - The tables and indexes match the models.
  - The downgrade drops the indexes, then the tables, in reverse order.
  - The backfill joins `workspace_members`, so creators who left the workspace are skipped.
- **The tests exercise real behaviour.**
  - A 17-route by 7-identity read matrix, plus write, owner and members edge cases.
  - The three default-role settings.
  - Comment lifecycle and mention edge cases: shared local parts, punctuation, private projects, recompute on edit.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **Workspace read-only roles can be raised above viewer by a non-admin project owner. The migration also makes read-only creators owners.**
   - Where:
     - `services/api/pycaret_server/api/project_access.py:92-99`: the explicit row is returned before the viewer cap, which applies only to `_default_role`.
     - `project_access.py:50`: `READ_ONLY_WORKSPACE_ROLES = {"viewer"}`.
     - `project_members.py:117-131`: `_target_member` accepts a viewer target for any role.
     - Migration `20261112_1000_9d47bdd659bf_...py:79-86`: the backfill grants `owner` with no workspace-role filter.
     - The test `test_project_roles.py:314` asserts this as intended.
   - What:
     - A plain workspace `member` who owns a project (every creator does) can grant `editor` or `owner` to a workspace `viewer`.
     - That viewer can then launch runs, edit specs, delete experiments, manage roles and delete the project.
     - The backfill does the same for any `viewer` or `service_account` who created a project before the migration.
     - `service_account` is not in `READ_ONLY_WORKSPACE_ROLES` at all, so it gets `editor` by default and can create and own projects.
   - Why it matters:
     - A non-admin can override a workspace admin's decision to make someone read-only.
     - The codebase already treats `viewer` and `service_account` as read-only workspace roles: `connections.py:58-59` (`SQL_RUN_ROLES`) and `use_case_templates.py:33-34` (`_WRITE_ROLES`).
     - This task's own `create_project` comment (`projects.py:66-70`) says a read-only role "must not be able to mint projects for itself". Being granted owner on someone else's project amounts to the same thing.
     - Quickstart (`sample_data`) lets `service_account` create projects, while use-case templates refuse it. The two creation paths are inconsistent.
   - Fix:
     - Cap explicit grants for read-only workspace roles at `viewer` in `effective_role`, `effective_roles` and `member_roles`.
     - Reject grants above viewer for those targets in `_target_member` (400).
     - Set `READ_ONLY_WORKSPACE_ROLES = {"viewer", "service_account"}`, or import a shared constant.
     - Add `AND m.role NOT IN ('viewer', 'service_account')` to the backfill.
     - Flip `test_explicit_grant_lifts_workspace_viewer`.
   - If the controller rules that explicit grants may lift read-only roles, then at minimum fix the backfill, add `service_account`, and record the ruling in the module docstring. This then drops to Minor.

2. **Integration hazard: routes merged into `studio-v2` after this base bypass or break the new helpers. The ensembles one merges silently.**
   - Where (on `studio-v2` HEAD `6cae9fed`, checked with a grep for old-signature calls):
     - `services/api/pycaret_server/api/ensembles.py:24,61,74` (Task 31) imports `_run_access` from `runs` and calls it with three arguments.
     - `llm.py:681-718,779` (Task 34): `suggest_pipeline` and the consultation decision use the workspace-level `_require_editor`.
   - What:
     - This branch changes `_run_access(run_id, user, db)` to require `min_role`. `ensembles.py` is a new file that this branch never touches, so git merges it without a conflict.
     - After the merge, `GET /runs/{id}/ensembles/options` and `POST /runs/{id}/ensembles` raise `TypeError` (500).
     - T34's routes ignore project roles:
       - A project `viewer` who is a workspace `member` can call suggest-pipeline. That is a write: it persists a consultation.
       - Under `none`, a member with no project access can call it on a private spec by id. They get the spec's advice back in the response.
     - `runs.py` will also conflict textually: T31 removed the blend and stack routes that this branch edited.
   - Why it matters: the brief asks for enforcement on every project route. After the merge, two routes 500 and two bypass roles. The report's route audit was done against the old base.
   - Fix:
     - Rebase this branch onto `studio-v2` HEAD before merging.
     - In `ensembles.py`, pass `"viewer"` for options and `"editor"` for create.
     - In `llm.py`, replace `_require_editor` in `suggest_pipeline` with `require_spec_role(..., "editor")`, and in the decision route with `require_project_role(db, user, row.project_id, "editor")` when `project_id` is set.
     - Add these routes to `READ_ROUTES` and `_write_calls`.

3. **Forbidden `docs/revamp` edit (controller-ruling violation).**
   - Where: `docs/revamp/release_notes_pycaret4.md:54-56,61` (diff lines 1606-1624).
   - What: four lines are appended to the Studio v2 session block (three `ADDED` and one `TESTS`). The binding ruling is that implementers do not edit `docs/revamp/*`. The release-note text belongs in the report, which also carries it.
   - Fix: restore the file to blob `1bb3a71d`. The controller reverts it at merge.

#### Minor (Nice to Have)
1. **The project name reveals hidden projects (report concern 3).**
   - Where: `projects.py:72-81` returns 409 `project 'X' already exists` for a project the caller cannot see under `none`. `sample_data.py:297` auto-numbers quickstart and template names against every workspace project, so "Churn prediction (2)" reveals a hidden "Churn prediction".
   - Fix: when the clashing project is not visible, return a generic 409 ("name not available"), or scope uniqueness differently.
2. **Other indirect listings still carry hidden-project data.**
   - `GET /workspaces/{id}/lineage` (`connections.py:662-690`) returns edges with run and experiment ids of private projects. These are ids only, not names.
   - `recommendations._target_for` derives a target column name from experiments in any project.
   - Promoted pipelines and registry versions expose `run_id`/`trial_id`. The report states this is workspace-scoped by design.
   - Fix: document these as accepted, or filter lineage by `visible_project_ids`.
3. **A project viewer can create a workspace pipeline template** (`pipeline_templates.py:146`). This is a write, and under `none` it republishes a private project's pipeline to every workspace member. Consider requiring editor.
4. **Wrong default label for workspace viewers in the Members tab.** `ProjectMembersSection.tsx:40-44,169` labels the default option "Editor (default)" for every non-admin row. For a workspace viewer, the effective default is Viewer. Use `m.source === 'default' ? m.role : ...` per row, or compute the label from `workspace_role`.
5. **Duplicate grant race.** `project_members.py:182-185` checks, then inserts. Two concurrent POSTs hit `uq_project_member` and return an unhandled `IntegrityError` (500). Catch it and return 409.
6. **Mentions inside code spans are still resolved server-side.** `comments.py:115` (`_MENTION_RE.findall(body)`) ignores backticks and fences, while the web does not highlight them. Harmless today because there are no notifications (report concern 4). Strip code before matching once notifications land.
7. **Mention highlighting is not stable.** Handles are recomputed from the current members (`comments.py:137`). When a second `alice@…` joins, old comments that say `@alice` stop highlighting, because the handle becomes the full email. Store the matched token alongside the user id.
8. **Test coverage gaps against "every permission edge."**
   - `_write_calls` (`test_project_roles.py:106`) covers 5 writes.
   - There are no role tests for these routes: run submit and cancel, tune, ensemble, blend, stack, spec execute, clone and delete by an editor, analysis run, notebook session start and stop, unpromote, the WebSocket (4403), external-deployment create, git publish and bind, consultation list filtering, onboarding counts, and the EDA plot check.
   - `test_delete_project_needs_owner` accepts `(403, 404)` for the outsider.
9. **The web still offers write actions to viewers outside the project page.** `ExperimentDetail` still shows "New run" and `RunDetail` still shows promote and tune. The API refuses them with 403. `ProjectDetail` hides its actions; the other pages could read `projectMembersApi.access`.

### Assessment
**Task quality:** Needs fixes

**Reasoning:** The authorization core, comment rules, renderer safety and migration are solid, and coverage at the base is complete. Three things block the merge:
- Workspace read-only roles can be raised to editor or owner by a non-admin owner, and by the backfill (Important #1, or a controller ruling).
- Routes from T31 and T34 merged since the base would 500 or bypass project roles (Important #2).
- The forbidden release-notes edit (Important #3).
