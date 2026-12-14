# RECSYS security review (branch feat/studio-v2-recsys, 2026-12-07)

Read-only review of `git diff main...HEAD -- services packages apps/web/src`. Tests not run.

## What is sound
- Authz: every by-id route goes through `_get` (recommenders.py:100), which requires workspace membership and answers 404 (not 403) for other tenants. Create needs `require_workspace_writer` (viewer/service_account refused), delete needs writer too. `data_source_id` is bound to the workspace (`own_data_source_id` + workspace check). Workspace-bound API keys are confined by the WorkspaceMember filter, so `_require_access` already limits them.
- Scopes: only `recommend` and `similar` accept a predict-only key (scopes.py:90-92, `{"read","predict"}`); list/create/get/delete fall under the default read/write rules, so a predict-only key cannot build or delete.
- Deserialisation: `Model.from_bytes` uses `np.load(..., allow_pickle=False)` on an `npz` made of unicode/numeric arrays only (engine.py:`to_bytes`/`from_bytes`); no pickle anywhere. The blob is produced by the server; the only other entry is the superuser-only restore.
- Bounds: interactions 300k (demo 50k), users 30k, items 20k, `READ_ROWS` 1.5M, blob <= 16 MB, 60 s deadline checked per ALS block and around SVD, `k` <= 50, id length 120, per-workspace recommender cap (10, demo 2), train rate limit 6/min per user (demo 2), serve rate limit per user, one build per workspace (`_begin_build`, 429 `recsys_build_busy`). No dense users x items matrix is built (sparse CSR; largest dense temporaries are 256 x n_items scoring batches ~41 MB and ALS blocks capped at 300k entries).
- Migration `e4b7c9d2a6f1` is a pure create_table with FKs (CASCADE on workspace, RESTRICT on user), single head on top of `c5f1a8d3e7b9` (current main head); unique (workspace_id, name). It will need a merge/rebase with the approvals migration when both land.
- Demo: smaller caps and limits are applied (create path). No demo block on serving, which is intended.

## MUST
1. services/api/pycaret_server/api/recommenders.py:332 `name=name` inside `_build_and_store` refers to a variable that only exists in `create_recommender` (`name = body.name.strip()` at line 259). pyflakes reports `F821 undefined name 'name'`. Every successful build ends in a NameError (HTTP 500) after the full training cost. Pass `name` in (or recompute `body.name.strip()`), and add a test that goes all the way to 201 (round-2 results were never read, so this slipped through).
2. recommenders.py:282 + `_begin_build`: the lock is only per workspace per process, and the builds run in the shared sync threadpool. With open signup, N accounts (or several workspaces of one account, 6 builds/min) can run N x 60 s CPU-bound builds at once and starve every other sync route. Add a global concurrency cap (semaphore with a short wait then 429, like `plot_render_concurrency`) and ideally count the table read/`prepare` time inside the budget (the 60 s deadline starts only in `engine.build`, after `_read_table` and `prepare`).

## SHOULD (not blocking)
- recommenders.py `_read_table` (parquet branch): `pd.read_parquet(BytesIO(blob))` loads every column before selecting; pass `columns=cols`. Same for the full-blob `read_bytes` memory spike (bounded by the upload cap).
- `recommend` returns `known` true/false and purchase-derived items for any customer id: a viewer, or a predict-only key, can probe whether an id (often an email) is a customer. Consistent with how serving works, but decide whether `viewer` should be able to call it (DC-6 hides sample rows from read-only roles).
- Predict keys are not bound to a deployment/recommender, only to their user's memberships (or the key's workspace when bound); mint workspace-bound keys for serving. Same model as `/deployments/*/predict`.
- `Model.from_bytes`/`_model` (recommenders.py:114): a corrupt blob raises a raw exception (500); wrap it into `recsys_not_found`/a coded 500. The per-process cache also means `delete` only clears the local worker.
- Build lock is per process (multi-worker deploys run one build per worker, documented in the report).

VERDICT: FIX
1. recommenders.py:332 undefined `name` (NameError on every build) plus an end-to-end 201 test.
2. recommenders.py:282 / `_begin_build`: global build concurrency cap, and include read/prepare in the time budget.
