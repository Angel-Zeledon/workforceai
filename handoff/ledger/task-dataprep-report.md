# task-dataprep report (DATAPREP-FINISH, 2026-12-06)

Branch `feat/studio-v2-dataprep`, worktree `sv2-dataprep`, final commit `2cff2518` (no new commits in this run). Design: `design-dataprep.md`.
This run supersedes the 2026-11-30 report's "NOT VERIFIED" status: both VPS suites now ran green on `2cff2518`.

## Verification on 2cff2518 (VPS, labels dpr2ci / dpr2py)
- tsc: exit 0. eslint (`--max-warnings 0`): exit 0.
- vitest ALL: 222 files passed, 2062 tests passed, 2 skipped, 0 failed.
- pytest (committed HEAD, one process per file):
  - test_dataprep_expr.py: 51 passed
  - test_dataprep_engine.py: 92 passed
  - test_dataprep_api.py: 27 passed
  - test_connections_new_kinds_api.py: 39 passed
  - test_public_api.py: 716 passed
  - test_error_codes.py: 7 passed
  - test_upload_gate.py: 20 passed
  - Total: 952 passed, 0 failed.
- The brief's ruff check was not run (ruff not available locally, and not part of the VPS scripts). Not verified.

## Corrections to the earlier report
- Child-process isolation is present on this branch (the earlier "no child process / not a hard kill" text is stale): `services/api/pycaret_server/dataprep/service.py` `run_isolated()` runs the build in a `subprocess` (`build_main.py`), with `start_new_session`, an address-space cap (`RLIMIT_AS`, `PYCARET_DATAPREP_PROCESS_MEMORY_MB`), a private TMPDIR, and `killpg(SIGKILL)` at timeout (`dataprep_timeout_seconds` + `dataprep_kill_grace_seconds`). Windows has no RLIMIT_AS and no process-group kill (only `proc.kill()`).

## Merge / code checks done earlier
- `main` merged into the branch (commit `54836854`); the two follow-up fixes (`260d0a4b`, `2cff2518`) are the vitest setup typing.
- Scan of changed .py files for broken escapes was done in the earlier run; the VPS pytest run imports every dataprep module, so a syntax break would have failed collection.

## Security-relevant surfaces (for the independent review)
- Formula parsing/evaluation: `services/api/pycaret_server/dataprep/expr.py`. Tokenizer + precedence parser to AST, then evaluated over pandas. No eval/exec. The only `getattr` (line ~760) is inside the `lower/upper/trim` branch on a fixed name map. Unknown functions refused; `__` names refused; limits on length, node count, depth, literal size and exponent.
- Recipe validation: `dataprep/recipe.py` (unknown fields dropped, version 1).
- Build engine: `dataprep/engine.py` (joins, as-of, pivot, unpivot, group, compute, sort, dedupe, sample). Row/column/cell/memory caps are checked before and after each step; `pd.read_csv`-style loading is bounded by the rows-read cap.
- Child process: `dataprep/service.py` (`run_isolated`, `_memory_limit`, `_kill_group`) and `dataprep/build_main.py`. Child inherits the environment of the server process (includes any secrets in env); it reads the data source row from the DB.
- Authorization: `services/api/pycaret_server/api/data_prep.py`. Preview uses `_require_access`; create/recipe update/recompute use `require_workspace_writer`; derivation read uses `_require_access`. `service.resolve_inputs()` refuses any input source whose `workspace_id` differs from the target workspace and any non-file-backed kind. The build itself (`compute_derived`) re-resolves inputs from the stored recipe at run time: a source deleted or moved out of the workspace after the recipe was saved is refused by that check, but this path has not been separately tested.
- Lineage leaks: `GET /data-sources/{id}/derivation` returns input names and ids; check that it does not expose sources the caller cannot read (only `_require_access` on the derived dataset is checked here, not on each input). Open point for the reviewer.
- Rate limits: preview 40/min/user, build 20/hour/user, 2 concurrent builds per workspace (429 `dataprep_busy`).
- Derived data lands in the object store as CSV with recipe and input sha256 fingerprints in `config`; refresh queues rebuilds only when fingerprints change.

## Not verified / not done
- ruff lint and format on the branch (not run).
- Windows runtime for the child-process limits (RLIMIT_AS, process-group kill) is not exercised: the VPS is Linux.
- Authorization of lineage/derivation responses for inputs the caller cannot read (see above).
- Earlier open items unchanged: no step reorder in the UI (remove and re-add), no SQL push-down for database inputs (database connectors are refused with `dataprep_input_unsupported`).
- No release-notes entry (docs/revamp is archival per CLAUDE.md).
