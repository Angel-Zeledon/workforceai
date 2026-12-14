# Integration 2 report
Pre-merge HEAD: fe18b482e8342f05ccf3a0bd8382815ff04dde0a

## Merges (all clean, zero textual conflicts; no conflict-resolution files)
1. cf47c7ab feat/studio-v2-t19 (auto-merged models.py). Migration collided on id b9c0d1e2f3a4 -> renamed to 2434ef130e34 (file 20261111_1300_2434ef130e34_add_trial_explain.py), down=e709b6490536. Commit fcf8b687. No test pinned the t19 id.
2. ebdc4d95 feat/studio-v2-t18 (auto-merged endpoints.ts, types.ts, schemas.py, app.py, db/__init__, models.py). Migration 7d3e91c4b5a2 down -> 2434ef130e34. Commit 42939b3f.
3. 95b99e28 feat/studio-v2-t43 (auto-merged app.py, audit.py, db/__init__, models.py; new workspace member). Migration 3c8f1a9d27b4 down -> 7d3e91c4b5a2. Commit 1b305b5a (final HEAD).

Chain: ... a8b9c0d1e2f3 -> b9c0d1e2f3a4 (t8) -> e709b6490536 (t22) -> 2434ef130e34 (t19) -> 7d3e91c4b5a2 (t18) -> 3c8f1a9d27b4 (t43). Single head.

## Migrations
- alembic heads: 3c8f1a9d27b4 (single). ALEMBIC_URL scratch DB: upgrade head, downgrade base, upgrade head all OK.
- Dev DB (.local-dev.db via PYCARET_DATABASE_URL): e709b6490536 -> 3c8f1a9d27b4 OK.
- test_signup migration test downgrades to a8b9c0d1e2f3; works unchanged on linear chain.

## Tests
- uv sync --all-packages --all-extras: OK (installed pycaret-monitor)
- test_explain, test_explain_api, test_runs: 22 passed
- test_pipeline_management + pipeline_specs_{api,execute,model,models} + pipeline_steps_catalog: 55 passed
- test_external_deployments, test_session22, test_batch_predictions: 45 passed
- packages/sdk-python/monitor: 14 passed
- test_signup: 16 passed; test_account: 20 passed (first combined run was killed by system memory reaper, rerun separately)
- ruff check on migrations, app.py, audit.py, db, runs, api: clean
- web typecheck, lint: clean
- vitest full: 248/250; PipelineStudioList "creates a pipeline" and RunResults "highlights lowest RMSE" hit 5000ms timeouts under memory pressure; both files re-run alone: 23/23 pass. Not run on pre-merge HEAD (flaky timeouts, pass post-merge).
