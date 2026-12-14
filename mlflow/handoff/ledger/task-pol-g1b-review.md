# Review: POL-G1b (feat/studio-v2-polg1b, 384e6e83..d196c364)

### Spec Compliance
- Spec compliant for G1-5..G1-10 and the unscoped-key test fixes. G1-8 scope labels / "Never" / copy feedback were already on the base (diff only adds the revoke ConfirmDialog); present at ApiKeysScreen.tsx:258-266, 114-120.
- Cannot verify: nothing material.
- merge-tree with feat/studio-v2: clean (tree cdffbb25). Duplicate-key check: base has neither `payment_provider_not_enabled` nor `cannot_demote_yourself` in errors.json; HEAD has each once. BF4's addition of `payment_provider_not_enabled` will merge as a duplicate or conflict (see Minor 3).

### Strengths
- LIKE escaping is correct (`\`, `%`, `_` escaped, `escape="\\"` passed); count uses same predicate; `total` returned. Admin users route stays `_require_superuser`-gated.
- `user_email` resolved in one IN query (no N+1) and added only to the two audit endpoints that are already superuser / workspace-admin gated.
- ConfirmDialog reuses the shared Dialog (role=dialog, focus trap, Escape, focus return, topmost-only Escape), error in `role="alert"`, translated. Not a duplicate: TypedConfirmDialog is type-the-name, a different pattern.
- Audit paging uses limit+1 to detect next page without a count; debounce plus Enter-to-apply; per-section error cards in QueueAdmin.

### Issues
#### Critical (Must Fix)
None.
#### Important (Should Fix)
1. No backend tests for the new server behaviour: `q` search (incl. `%`/`_` literal matching - the very "\%" bug fixed on resume), `total`, and `user_email` on both audit endpoints. Grep of services/api/tests finds none. Add tests (search by email/display_name, `q=%` matches nothing/only literal, total with filter, non-superuser 403, audit `user_email` present and null for deleted user).
2. admin.py `list_users`: `limit`/`offset` are bare ints (no `Query(ge=0, le=...)`). `limit=-1`/huge values pass through; the audit endpoints already use `Query(ge=1, le=500)`. Bound them (pre-existing but the task is the search/paging rework and the review focus named bounds).
#### Minor (Nice to Have)
1. Multi-file vitest in single-fork mode is not clean: AdminUsers+ApiKeys+Audit+Secrets+Queue together gave 9 failures on two runs (different tests each time: "multiple searchbox", 404s, "New secret" button not found). Each file passes alone (AdminUsers 7, Audit 6, Secrets 4, ApiKeys 8, Queue 2). Looks like shared mock/DOM state or load, not a product defect, but the report's "5 files all pass" was not reproducible together. Worth checking test cleanup (`vi.restoreAllMocks`/RTL cleanup) before relying on grouped runs.
2. audit.py `_serialise_all(db, rows)` has an untyped `rows` param. Workspace admins now see emails of actors in their workspace's log, including a platform superuser acting there; acceptable but should be a conscious decision (note in release notes).
3. errors.json: `payment_provider_not_enabled` uses `{provider}` (single brace) while the file's interpolation convention is `{{x}}`; and it will collide with BF4's key. The pre-existing mojibake in these json lines (`�`) is in the diff as-is; verify the file encoding is not being corrupted by the editor on merge. Resolve at merge by keeping one entry.
4. ConfirmDialog: Cancel stays enabled while pending and Escape/backdrop close mid-request; harmless but the pending mutation continues silently.

### Checks run
- pytest test_session19, test_account, test_security_audit_secrets: 58 passed (455s).
- vitest per file: all pass; combined run flaky (Minor 1).
- `npm run typecheck`: clean. eslint on touched files: clean.

### Assessment
**Task quality:** Needs fixes (small).
**Reasoning:** Implementation is sound and secure (no email leak to non-admins, correct LIKE escaping), but the new server behaviour is untested and `limit` is unbounded.

CHANGES
1. Add API tests for `/admin/users?q=` (escaping, total, 403) and `user_email` on `/admin/audit-logs` and workspace audit-logs.
2. Bound `limit`/`offset` on `list_users` with `Query(ge/le)`.
