# perm-coherence report (wave 2)

Branch `feat/w2-perm-coherence`, base INT22b a889e593e, `feat/studio-v2-int22` merged at the end (clean, single Alembic head `2cdeb324ffd5`).

## Model
Resource-level access over workspace roles (see release notes). Effective level: admin -> owner; non-member/annotator/no `workspace.read`/unreadable project -> none; else max(workspace default unless restricted, creator or transferred owner, grants by user/group/idp group); a grant is capped at viewer when the member's role lacks the kind's write permission. Saved queries and pivots keep owner-only edit unless granted.

## Decisions applied (coordinator)
1. Sharing shares results; row security stays the viewer's; only readers of the data share/link/embed (test `test_perm_sharing.py`, help tip `accessSharedResults`).
2. Workspace default visibility for new items (admin only; SQLAlchemy `after_insert` writes the restricted row in the same flush).
3. No hook tricks; normal commits.

## Not done / seams
- Replacing `require_workspace_writer` and branch-local checks by `authz.require`, new job-profile roles (`data_engineer`, `ai_engineer`) and the `WorkspaceRoles.tsx` matrix update from waves.md section 9 were not in this brief and are untouched (persona presets stay out of RBAC).
- Children of a hidden parent other than dataset versions, agent versions and workflow runs (e.g. agent publications) are not masked in lineage.
- Existing public links / embed tokens survive a restriction (shown in the panel).
- Web typecheck/eslint/vitest and the regression suites of other areas: pending in prod (owner policy), except those named below.

## Tests
Run labels in `handoff/testrig/logs`: `w2-perm-1` (first run: 103 passed, 12 failed: product bug in search (local `perms` shadowed the import) plus test-only issues, all fixed), `w2-perm-2` (merged HEAD: perm, sharing, authz routes, error codes, bi_rls, entity_graph: 164 passed; 1 failure = usage-key literal missing the two new keys, 3 errors = test fixture name, both fixed), `w2-perm-3` (perm_coherence + perm_sharing + the bi_rls caps test: 44 passed, EXIT 0).

Web typecheck / eslint / vitest (AccessPanel.test.tsx, UsagePlan, helpCoverage): pending: integrated web build (owner policy). Regression suites of other areas: pending in prod.
