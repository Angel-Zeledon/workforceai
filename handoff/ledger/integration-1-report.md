# Studio v2 integration-1 report

Branch feat/studio-v2, base b97bee55.

## Merges (all --no-ff, in order)
1. t8 (3c85e82f): no conflicts.
2. t22 (9fde78d9): no textual conflicts; two migration files shared revision b9c0d1e2f3a4 (see below).
3. t12 (5051e26f): no conflicts, including uv.lock and services/api/pyproject.toml (no regeneration needed).
4. t21 (74d2c82c): no conflicts.
5. t11 (1f514152): no conflicts. data_sources.py auto-merged; inspected: t21's `_registrable_kinds()` allowlist and `invalidate_profile_cache` (used from connections.py) coexist with t11's target-keyed `_PROFILE_CACHE` (stamp, sample_rows, target, payload) and signals.
No file needed manual conflict resolution, so ruff was run on app.py, data_sources.py, connections.py, recommendations.py and migrations/versions: clean.

## Migration re-chain (e677cd37)
t22's file renamed to 20261111_1200_e709b6490536_add_batch_predictions.py; revision e709b6490536, down_revision b9c0d1e2f3a4 (t8). Chain: a8b9c0d1e2f3 -> b9c0d1e2f3a4 -> e709b6490536. `alembic heads` shows one head. upgrade head -> downgrade base -> upgrade head on a fresh SQLite file (ALEMBIC_URL) succeeded; `alembic current` = e709b6490536 (head). No test pinned t22's id, but test_signup's migration test used `downgrade -1` assuming t8 was head; changed to `downgrade a8b9c0d1e2f3` (commit after 94139352).

## Fix (94139352)
app.py no longer imports `engine` at module level; `_lifespan` resolves `importlib.import_module("pycaret_server.db.session").engine` at call time. Reproduction before fix: test_profile_signals.py + test_profile_signals_api.py in one process -> 38 passed, 11 errors. After fix, with test_recommendations_api.py added: 61 passed.

## Verification
- test_signup.py: 1 failed (migration test, -1 assumption) -> fixed -> 16 passed
- test_batch_predictions.py + test_session21.py: 28 passed
- test_exports.py: 18 passed
- test_datasource_driver_*.py + connections tests (-m "not integration"): 109 passed
- test_profile_signals + _api + test_recommendations_api (one invocation): 61 passed
- test_pipeline_specs*.py + test_runs.py: 48 passed
- test_api.py -k describe: 5 passed
- engine test_catalogue.py: 9 passed
- ruff: clean
- web: typecheck, lint, test (31 files / 175 tests), build all pass (chunk-size warning only)
Pre-merge baseline not run (the one failure was a merge-induced test assumption, fixed).
