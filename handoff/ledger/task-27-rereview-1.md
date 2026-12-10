# Task 27 re-review 1: Project roles and comments, fix round 1

This is a scoped re-review of what changed on `feat/studio-v2-t27`:
- **Merge `dcbbe5e1`.** It brings in `feat/studio-v2@49ee25f4`. I read `review-t27-merge-dcbbe5e1.diff` (1031 lines, `git show --cc`).
- **Fix commits.** `3545b051` (API) and `dbcc2d15` (web). I read `review-dcbbe5e1..dbcc2d15.diff` (733 lines).
- **Report notes.** "## Fix round 1".

I read both diffs in full: the merge first, then the API, tests and web of the fixes. I made no changes and ran no tests. Every check below was a read or a grep on the merged tree at `dbcc2d15`.

### Spec Compliance
- ✅ All three Important findings of the first review are fixed. The Minors in scope are fixed too.
- ⚠️ Cannot verify from the diffs:
  - The full API suite, `npm test` and `npm run build` were still not run (memory constraint, see the report). The counts in the report (36 / 41 / 26 / 8 tests, and the vitest numbers) are the implementer's claims.
  - The light/dark and 375px rendering of the disabled role options was not checked visually.

### Verification of the earlier findings

**Important #1: read-only roles raised above viewer. Fixed, per the ruling.**
- `project_access.py`:
  - `READ_ONLY_WORKSPACE_ROLES` is now `{"viewer", "service_account"}`. That matches `connections.SQL_RUN_ROLES`, `use_case_templates._WRITE_ROLES` and, on `studio-v2` HEAD, `drift_alerts._READ_ONLY_ROLES`.
  - `cap_for_workspace_role` is applied in all three places a role is computed: `effective_role`, `effective_roles` and `member_roles`. Grants written earlier, or before a demotion, are therefore capped as well (test `test_stale_grant_is_capped_for_read_only_roles`).
  - `visible_project_ids` needs no change. The cap never turns a role into `None`, so visibility is unaffected.
- `project_members._target_member(..., role)`:
  - POST and PATCH above viewer for a read-only member return 400 with a readable message.
  - Viewer grants, and DELETE, still work. An owner can therefore move a stale `owner` row down to `viewer` or drop it.
- Migration backfill: the `WHERE m.role NOT IN ('viewer', 'service_account')` clause is correct. The new `test_backfill_makes_only_editing_creators_owners` runs a real alembic upgrade from `a4e7c2b9d150` to head and checks that only the `member` creator becomes owner. The viewer, the service account and the creator who left the workspace get nothing.
- The test that asserted the old behaviour was replaced. `test_service_account_is_read_only` covers project creation (403).

**Important #2: routes merged after the base. Fixed in the merge.**
- **Conflict resolution.**
  - `runs.py` keeps T31's removal of the legacy blend and stack routes. `--cc` shows no residual hunk, and `grep blend|stack` finds no route left in `runs.py`.
  - `llm.py` takes the union of the imports. `PipelineSpec` and `Project` are dropped; they are now unused because `require_spec_role` loads them.
  - `endpoints.ts` takes the union of the imports.
- **Glue.**
  - `ensembles.py:61,74` now pass `"viewer"` (options) and `"editor"` (create).
  - `suggest_pipeline` uses `require_spec_role(..., "editor")`. A missing or deleted spec, or one the caller has no access to, answers 404. The old 500 for a spec without a project is gone.
  - `record_decision` uses `require_project_role(row.project_id, "editor")`, and falls back to the T34 workspace `_require_editor` only when `project_id` is null. Every `pipeline_recommendation` row has `project_id=proj.id`, so the fallback only covers legacy or other rows.
  - The T34 test now expects 404 for a non-member. That is consistent with the no-probing rule.
- **Sweep.**
  - `git diff 70d32374 49ee25f4 -- services/api/pycaret_server/api` adds exactly four routes: two ensembles routes, suggest-pipeline and decision. All four are covered.
  - A grep of the merged tree finds no caller of `_run_access`, `_trial_access`, `_experiment_access`, `_live_spec`, `_project_for`, `_trial_workspace`, `_analysis_access`, `_project_access`, `_notebook_access` or `_session_access` without a role.
  - `ensembles.router` is mounted (`app.py:222-223`).
  - New tests cover the four routes across all seven identities.

**Important #3: forbidden `docs/revamp` edit. Fixed.** `release_notes_pycaret4.md` is back to blob `1bb3a71d`. `git diff --stat 49ee25f4 dbcc2d15 -- docs/` is empty, so the docs are unchanged against `49ee25f4`.

**Minors included in the round:**
- **Default label in the Members tab: fixed.** The API returns per-member `default_role` and `workspace_read_only`. The tab shows each member's real default ("Viewer (default)" for workspace viewers) and disables Editor and Owner for read-only members. Vitest covers both.
- **Duplicate grant race: fixed.** `IntegrityError` is rolled back and answered with 409. The test forces the race by patching `_explicit`.
- **Save-as-template: fixed.** It now needs editor (`pipeline_templates.py:147`) and is tested across all identities.
- **Run write actions hidden from viewers: fixed.**
  - `useProjectAccess` returns `canEdit = true` until the role is known or when it cannot be fetched. That is acceptable, because the API is authoritative.
  - `RunDetail` hides Cancel and the TrialsCard Blend/Stack buttons and bulk bar.
  - `RunResults` drops ensemble picking (`ens = null`) for viewers.
- **Parked per the ruling:** the 409 that reveals a taken name, the lineage and recommendation leaks, and the mention edge cases. Not re-flagged.

### Side effect: service accounts can no longer create projects
- I checked every user of the shared set (grep `READ_ONLY_WORKSPACE_ROLES`). It gates only:
  - `projects.create` (`projects.py:67`)
  - quickstart (`sample_data.py:431`)
  - grants (`project_members.py:145`)
- The roles `owner`, `admin`, `project_admin`, `ml_engineer`, `data_scientist` and `member` are unaffected. So are superusers, who have no membership row.
- Use-case templates already refused `service_account` (`_WRITE_ROLES`), so the two creation paths now agree.
- Onboarding (`get_onboarding`) is read-only and unaffected.
- No test or fixture creates projects as a `service_account`. The only other `service_account` hits are the unrelated BigQuery GCP driver.
- Broader consequence: a `service_account` is now a project viewer everywhere. It can no longer submit runs, promote or comment.
  - This follows the ruling, and the spec (§17.2) defines no permissions for the role.
  - If automation needs write access, an admin must give that account a write workspace role (`ml_engineer`, for example).
  - This belongs in the release note, and is not a defect.

### Strengths
- The cap sits in one function, which the single-project, batch and member-listing paths all apply, so the three cannot drift apart.
- The backfill test runs the real migration chain instead of `create_all`, which is the first test that does.
- The merge glue is minimal and leaves T31 and T34 behaviour intact for editors.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **Merge-time: two alembic heads once this branch meets `studio-v2` HEAD.**
   - Where: `9d47bdd659bf` has `down_revision = "a4e7c2b9d150"`. Since `49ee25f4`, `studio-v2` has added `e70c762be3f4` (T24, `20261111_1800_e70c762be3f4_add_drift_alerts_and_retrain_decisions.py:20`), with the same `down_revision`, via commit `467c0d55`.
   - What: after the next merge, the history has two heads.
     - `db/bootstrap.py:53,77,87` calls `upgrade head`, which fails with "Multiple head revisions". That breaks startup on existing databases and the CLI migrate.
     - The new `test_backfill_makes_only_editing_creators_owners` (`upgrade head`) fails the same way.
     - There is no textual conflict, so the merge succeeds silently.
   - Fix: when merging, set `9d47bdd659bf`'s `down_revision` to `"e70c762be3f4"` and update its `Revises:` header. That is the same re-chain as `467c0d55`. The backfill test then still works, because it only touches the users, workspaces, workspace_members and projects tables, which T24 does not alter.
   - This is not a defect of the fix round, which correctly targeted `49ee25f4`. It is the one thing the controller must do at merge.

#### Minor (Nice to Have)
1. **Trial-detail Promote and Tune are still shown to project viewers** (`apps/web/src/pages/TrialDetail.tsx:253-258` and the tune/ensemble drawer).
   - Severity: Minor. The API refuses with 403, which is tested for promote, tune and ensemble through the role matrix. The page surfaces the error, so there is no security or data impact. It is only a dead-end click for a read-only user.
   - Fix (follow-up): call `useProjectAccess(run.project_id)` and gate the buttons the way `RunDetail` now does.
2. **`useProjectAccess` uses `retry: false`, while `CommentsPanel` and `ProjectMembersSection` use the default retry.** All three share the query key `['project-access', id]`. Whichever mounts first sets the retry behaviour for the shared cache entry. This is harmless, but the options could be made consistent, for example by having `CommentsPanel` use the hook.

### Assessment
**Task quality:** Approved, with one merge-time must-fix.

**Reasoning:** All three Important findings and the Minors in scope are fixed and tested. The conflict resolutions and the post-base glue are correct, the route sweep is clean, `docs/revamp` is unchanged against `49ee25f4`, and the service-account side effect only touches project creation and writes for that role, as ruled.

**Must-fix list (at merge into `studio-v2`):**
1. Re-chain migration `9d47bdd659bf` onto `e70c762be3f4`: set `down_revision` and the `Revises:` header (Important #1). Then confirm a single head with `alembic heads`, and run `test_project_roles.py -k backfill`.
