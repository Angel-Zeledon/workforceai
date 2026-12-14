# c1 fix: ops area (branch fix/c1-ops, base 03a94e223)

## Root causes and fixes
- test_backup_restore (20): the startup `sweep_slot_files` created an empty `.image-slots` dir in the artifact dir. It no longer creates it (images/limits.py).
- test_error_codes (6): cherry-picked automlplus `e870acb89` (inlined te_plus codes, `_bad`->`_invalid`); scan skips `exc.code` re-raises (scale/recipes.py); added the missing `forbidden` string (en+es); stored-not-raised `genai_online_*` / `scale_*` codes listed in `tests/_error_codes.py` EXTRA.
- test_reasoncodes (9): fixtures store pipelines with `joblib.dump`; `serving._load` only used cloudpickle ("STACK_GLOBAL requires str"). It now falls back to joblib (imports/exports are joblib too).
- test_workspace_bound_keys: `ownership` owner-only routes did not check membership; `_require_owner` now calls `_require_access` first.
- test_labeling annotator wall: a workspace the annotator is not a member of was not walled; now walled like everywhere else when the person is annotator-only (auth/annotator_policy.py).
- test_security_auth_sessions: `auth/tokens.py` cached settings at import; now reads `get_settings()` at call time (test_upload_gate adapted).
- test_metrics drivers: seeded "Orders" became `count_distinct(order_id)`, which made average order value unsupported; `count_distinct` of a unique column is now additive for the drivers engine (metrics/compute.py).
- Tests following deliberate later changes: test_session22 (coded 422), test_repro_costs_api (params.name), test_crm_push (`reasons` field), test_email_reset (`cost_alert`), test_signup (extra notebook config keys), test_sql_guard (py3.13 IPv4-mapped IPv6 str), test_ownership (sign-up now creates a personal workspace; pick the shared one), test_onboard_start (agency plan gate retired: test removed).
- test_egress mssql: needs unixODBC, absent from the test image (present in infra/docker/Dockerfile.api); the test skips when pyodbc cannot load.

## Runs
- c1fix-ops-1 (all 17 files, before the second round): 21 failed / 873 passed.
- c1fix-ops-3 (the failing files + neighbours): 2 failed (uplift 120 s timeout under load in test_onboard_start, passed in ops-1; metrics ratio), 213 passed, 1 skipped.
- c1fix-ops-5 (test_metrics + test_onboard_start): 19 passed, EXIT 0.

## Left
- test_egress mssql case is skipped in the rig; add unixodbc to handoff/testrig/Dockerfile.pytest to run it.
- test_onboard_start discount uplift test is load sensitive (120 s budget).
