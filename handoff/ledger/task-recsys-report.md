# RECSYS report (2026-12-07)
Branch feat/studio-v2-recsys (worktree sv2-recsys) from main 2b5700de. Design: design-recsys.md.

Built: engine (numpy/scipy ALS + SVD, offline eval vs popularity, cold start, similar items), recommenders API + migration e4b7c9d2a6f1, Recommender tab on Deployments (en/es, HelpTips), tests.
Round 1 (commit before fixes): py 11/12 engine (1 flaky threshold), api 9, error_codes 7, public_api 754 passed; ci TSC0 ESLINT0 vitest 2078 passed / 1 failed (ambiguous label query).
Fixes: test threshold and query; one build per workspace (429 recsys_build_busy), build runs in the threadpool (plain def route).
Round 2: recsys-py2 and recsys-ci2 submitted on the final commit; results not read by me (no polling) - controller to read logs.
Not done: public form, ONNX, Klaviyo/email actions, retrain on refresh, MCP tool. The build lock is per process (multi-worker deploys could run one build per worker).
Decisions: sync train, 60 s cap; model stored as base64 text (backup round-trip); sampling is reported in metrics.

## Review round (security review = FIX)
MUST 1: `name` was undefined in `_build_and_store` (F821, every build would 500 after training); now `name = body.name.strip()`. New API tests run a full build and check the row, name and lock release. pyflakes/ruff are not installed on this PC; I checked the function's names by reading it.
MUST 2: process-wide cap of 2 concurrent builds (plus 1 per workspace), both answer 429 `recsys_build_busy` with Retry-After; the 60 s budget now covers reading and preparing the table (the rest goes to training). Tests: workspace lock, global cap.
Submitted recsys-py3 (engine, recommenders API, error codes). recsys-py2 / recsys-ci2 were already queued and not resubmitted; no vpsci rerun for this commit (web unchanged since ci2). Results not read by me (no polling).
