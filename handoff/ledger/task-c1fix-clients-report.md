# c1 fix report: area `clients` (worktree .worktrees/fix-c1-clients, branch fix/c1-clients)

## Result
All assigned failing files pass in Docker (labels in logs/ of handoff/testrig):
- mcp-server: `c1fix-clients-5` 130 passed (was 101 failed + 4 errors)
- sdk-python: `c1fix-clients-12` 261 passed, 1 skipped (was 2 collection errors + 2 autolog failures)
- API test_mcp_mount + test_mcp_flow_e2e: `-8` 17 passed (e2e alone takes ~2 min; it was slow, not hung)
- API notebook_management_api: `-14` (only the servers file failed); notebook_servers_api: `-15` 45 passed
- API tracking_parity, tracking_reports, tracking_import, run_downloads, tracking_compat_runs: `-16` 134 passed + 2 compat failures, fixed afterwards and verified in `-20`
- API tracking.py + tracking_compat_runs.py: `-20` 59 passed
- API genai_traces + llm_eval: `-13` 26 passed

## Root causes and fixes
Product code:
1. SDK `mlflow_es/tracking.py` was shadowed by the `tracking/` package: moved to `tracking/_job.py`, exported `JobRun`, `is_main_process`. `Serving`, `verify_callback_signature` were in `__all__` but not imported.
2. SDK autolog: newer scikit-learn defines `fit` on `BaseSearchCV`, so the grid-search wrapper never applied and each CV fold logged a run. Patch the class that owns `fit`.
3. MCP `TOOL_SCOPES` lacked 8 tools (notebook x3, foundation models, finetune jobs, metric definitions x2, model validation): `build_server` raised KeyError.
4. API demo restrictions: `POST /monitor-alerts/{id}/acknowledge` had none.
5. `notebooks/tickets.py`: `now or time.time()` treated `now=0` as unset, so an expired ticket was accepted (real bug).
6. Notebook proxy route now strips upstream `x-frame-options` / CSP itself (fake and agent paths did not go through the tunnel's cleaner).
7. `tracking.service.log_inputs`: duplicate dataset in one request hit the unique key (409); autoflush is off, dedupe in-loop.
8. `tracking_compat` run create / set-tag: `log_batch` re-reads the counters row (populate_existing) and dropped the uncommitted name/notes/parent. Commit before `log_batch`.
9. ONNX sandbox: `RLIMIT_FSIZE=0` killed the worker at start-up with onnxruntime 1.28 (verified in Docker); now 16 MiB.

Tests (each encodes behaviour a later change replaced):
- two MCP tests lost `@respx.mock` in a merge (restored)
- genai size test used 200 bytes under the Settings floor of 1024
- notebook management tests sent the raw ipynb; the PUT contract is `{content, base_sha256}` (web client, test_notebooks_lite)
- tracking parity: error `params` are top-level in the envelope; notes cap floor is 100; depth cap N allows N levels; usage items only listed in evaluation mode (also the import-cap test)
- report export: a platform superuser reads every run by design, so test uses an ordinary member
- nginx artifacts location now also covers the protocol path; models zip names files from the model name (`02_cmd.pkl`)

## Left / notes
- `test_hpo_api.py` uses the same old `["detail"]["params"]` envelope; not in my area, left for the train/ops owner.
- Shared rig was slow (up to 54 min for one run); tracking tests need `PYTEST_ADDOPTS="--timeout=400"` under load (90 s was too tight for module fixtures).
