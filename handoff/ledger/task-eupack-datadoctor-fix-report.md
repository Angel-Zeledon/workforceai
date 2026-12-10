# eupack / datadoctor fix report

Submitted (controller to read results, no local polling): eupack-py2, ddoc-ci2, ddoc-py2.

- eupack (sv2-eupack): test_non_finite_values_reject_only_that_record was wrong. RequestHygieneMiddleware turns NaN/Infinity into null before the route, so only the null-prediction record is rejected (accepted 3, rejected 1). Test updated; code unchanged. Note: the route's _has_nonfinite check is effectively dead code behind the middleware.
- datadoctor (sv2-datadoctor): useDoctor moved to apps/web/src/components/doctor/useDoctor.ts (react-refresh rule); PipelineStudio import updated. check_dataset was missing from TOOL_SCOPES in packages/mcp-server/mlflow_es_mcp/server.py; added as "read". ESLint not run locally (no node_modules).

## Review fix (raw cell values)
Removed `_example()` from the bad_dates message (checks.py); params.examples values truncated to 40 chars; the doctor route strips params.examples for non-writers (require_workspace_writer raising). MCP check_dataset already omits params; test now asserts a planted value never appears. Tests added in test_data_doctor.py. No web change.
Submitted: ddoc-py3 (doctor pytest files + mcp test_tools.py). ddoc-ci3 not submitted (no web change). ddoc-ci2/ddoc-py2 still queued (stale for py: superseded by py3).

## ddoc-py3 failure
Doctor pytest files passed (25 + 5). Only test_check_dataset failed: the VPS image has an older installed mlflow_es SDK without datasets.doctor, and tests/conftest.py only put the MCP package on sys.path. Fix: conftest now also puts packages/sdk-python first (not verified locally; respx missing here). Submitted ddoc-py4 (packages/mcp-server/tests/test_tools.py).
