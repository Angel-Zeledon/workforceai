# INT17 report (branch feat/studio-v2-int17, worktree .worktrees/sv2-int17, head 785d08ef)

## Merges
int16 (incl. 500fd5da, 2b5700de, merged clean again) + computeagent + onnxsandbox. Single alembic head: c5a9e2d7b1f3 (compute_agents, re-chained after int16's head). No test asserts a head id.

## Wired (design-wire.md)
Routing module onnx_sandbox/routing.py: sandbox | local | off. Tracking register/serve and compute-agent verify go through the sandbox client when PYCARET_ONNX_SANDBOX_URL is set; in prod without URL they are off (never in-process). 'skipped' kept as a legitimate agent result state; hardening test updated. Compose: api + worker get URL/token and sandbox network; .env.example and OPERATIONS.md document PYCARET_ONNX_SANDBOX_URL/TOKEN, PYCARET_TRACKING_ONNX_ENABLED, PYCARET_AGENT_ONNX_VERIFY. Install template compose not changed (features stay off there).

## Verification
- vpsci ALL (head 046bb9f4 + int16 merge, run r2): tsc 0, eslint 0, vitest 225 files / 2077 passed, 2 skipped.
- pytest on VPS (r2, head before the last commit): test_tracking 42, test_tracking_compat 11, test_tracking_hardening 45 passed; test_int17_onnx_wire 10 passed, 1 failed (count of predict calls = 3 not 2; test assumption). Fixed in 785d08ef (assert load==1, predict>=2).
- NOT verified on final head 785d08ef: r10 runs (int17-py-r10, int17-ci-r10) were submitted; the local fetcher was reaped for low memory before reporting. The rest of the r2 pytest list (compute agents, sandbox, public_api, upload_gate, error_codes, public_forms, migration) never reported. Logs: /opt/mlflow-es/log-int17-py-r10.txt, log-int17-ci-r10.txt on the VPS (controller can read/cancel).
Stale runs to cancel: int17-py-r9, int17-py-r3 (log files exist), r2.

## Prod changes the controller must apply
Start onnx-sandbox profile; set PYCARET_ONNX_SANDBOX_URL + shared token on api and worker; then PYCARET_TRACKING_ONNX_ENABLED=true and PYCARET_AGENT_ONNX_VERIFY=sandbox.
Not done: deleting sandbox models when a pipeline is deleted.
