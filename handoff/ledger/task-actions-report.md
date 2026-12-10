# Report: Actions after prediction (branch feat/studio-v2-actions)

Worktree: C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/sv2-actions. Final head: ef792a77. Design note: design-actions.md.

## Built
Rules on a trigger (schedule finished, drift alert, retrain finished, deployment errors) with a condition on results, delivered to destinations (signed webhook, Zapier/Make/n8n recipes, Telegram, Slack, email), with delivery log and retry. Backend: pycaret_server/actions/*, api/actions.py, alembic e4b8d2f6a1c7. UI: Actions tab on the deployment page (rules, wizard, destinations, recipes, log), en+es with HelpTips. MCP tools to list/test actions. Docs en+es. Safety: SSRF guard, timeouts, retries, caps, encrypted secrets, escaped templates, row limits, roles, demo read-only.

## Verification
Head 5177e829 (before the last commit), VPS pytest: test_actions 33 passed; test_pred_schedules 37; test_error_codes 7; test_webhooks_events 7; test_demo 37; mcp-server test_tools 34. All passed.
Head 5177e829 vpsci: eslint 0, vitest 227 files / 2090 passed, 2 skipped, but tsc crashed with an internal compiler error (TSC=1) on dynamic i18n keys in the Actions components.
Fix 1d9a3367: dynamic keys go through a loose `dyn(t, key)` helper (actions.helpers.ts). Frontend only, no backend change.

## Not verified
vpsci ALL on 1d9a3367 has NOT reported. Several earlier runs were killed (VPS pause, then local memory reaping of my wait process). Final runs actions-py-r10 and actions-ci-r10 were submitted on 1d9a3367 and run server-side; their results were never fetched. Fetch with: bash vpsfetch.sh actions-py-r10 actions-ci-r10. Expect TSC=0; if tsc still fails, the crash is in another call inside a JSX expression.
Earlier runs actions-ci-r2b/r2c/r2d, actions-py-r9, actions-ci-r9 were killed or stopped by me and are stale (controller can cancel any remaining).

## Decisions for the owner
WhatsApp, Shopify, WooCommerce and Holded are phase 2 (design note only).

## Update 2026-12-07 (final)
actions-py-r10 on 1d9a3367: all green (33+37+7+7+37+34). actions-ci-r10: ESLINT=0, vitest 2090 passed / 2 skipped, but TSC=1 (compiler crash 'No error for last overload signature' inside a JSX call expression). The dyn() helper did not remove it.
Likely cause (not reproduced locally, no node_modules): ruleSentence(t, r) passed the heavily overloaded typed translate function to a plain function type inside JSX. Fix ef792a77: ruleSentence takes a loose LooseT and the call site casts. All static t() keys were checked to exist in the en deploy.json.
Submitted actions-ci-r11 (vpsci ALL) on ef792a77, awaiting controller. Backend untouched since r10 (pytest green). If TSC is still 1, the crashing call is another JSX call expression in components/actions or DeploymentDetail.tsx; narrow by excluding files.
Stale runs to cancel if still queued: actions-ci-r2b/r2c/r2d, actions-py-r9, actions-ci-r9.

## Update: security review fixes (head after ef792a77)
Review: task-actions-review.md (FIX, one MUST). Done:
- MUST: dispatch._gate applies to send_test and retry: disabled destination -> 409 action_destination_disabled; hourly (rule + workspace) and daily email caps -> 429 action_rate_limited / action_email_limit, with tests and retries counted; retry of a cap-skipped row -> 409 action_retry_capped (and retryable=false in the log). Codes in en+es errors.json.
- SHOULD done: sample_rows default 0 (API and wizard); Slack template literal text escaped (no <!channel>/<@U>); raw run error text no longer sent or stored (error_code only); POST/PATCH destination routes are SESSION_ONLY for API keys.
- Not done (left as SHOULD for later): time-bounded synchronous dispatch, 16+ char signing secrets, coalescing skipped rows, UI note that writers can route to any destination.
- Tests added in test_actions.py for each item.
Submitted actions-py-r12 (test_actions.py, test_error_codes.py) and actions-ci-r12 (ALL) on the new head, awaiting controller. actions-ci-r11 (ef792a77) is now stale: cancel it if still queued (r12 supersedes it; it contains the same tsc fix).

## Update: r12 result
actions-py-r12: test_actions.py 40 passed; test_error_codes.py 5 failed (the manual-send error mapper passed a variable as the error code). Fixed with literal codes; resubmitted as actions-py-r13 (test_error_codes.py + test_actions.py), awaiting controller. actions-ci-r12 (ALL) was submitted on the previous commit; the fix touches backend only, so it stays valid for the web side.
