# task-llmbase report (2026-12-13)

Branch feat/studio-v2-llmbase (worktree .worktrees/sv2-llmbase), created from feat/studio-v2-enterprise (5cda8dc68). Not pushed.

## What merged
- feat/studio-v2-genaiops: its tracing/prompt-registry code was already inside enterprise (merge-base 1eff7893a). Only 1 commit was new (56e785859, a note in task-genaiops-report.md). Merged with an explicit merge commit, no conflicts.
- feat/studio-v2-ragops: 5 commits (RAG pipelines, gateway guardrails, session/tool evaluation, playground, SDK, MCP tools, UI en+es, docs). ragops does NOT contain genaiops-after-1eff7893a, and genaiops does not contain ragops (merge-base 6127d5632). Explicit merge commit.
- (No task-ragops-report.md exists in the ledger; read design-ragops.md and the branch log instead.)

## Conflicts and resolution
- apps/web/src/components/genai/TraceDetailView.tsx: lucide import list; kept both `Lock` (enterprise) and `Play` (ragops).
- packages/sdk-python/mlflow_es/client.py: imports; kept `Costs, Repro` and `AgentEval, Guardrails, RagOps` (ragops import placed first for isort order).
- Auto-merged cleanly (checked): app.py, openapi.py, config.py, db/__init__.py, _error_codes.py, en/es errors/genai/nav JSON, resources.ts, nav.ts, mcp server.py, docs mdx.

## Alembic
97 revisions parsed. Before the fix there were 2 heads: a8c2e4f6b1d3 (prediction_trace, down f7d2b4a6c8e1) and 9c4e1a7b2d65 (ragops, down n1b3d5f7a9c2).
Added merge migration 20261213_1100_c5e7a9b1d3f2_merge_ragops_prediction_trace.py: revision c5e7a9b1d3f2, down_revision (a8c2e4f6b1d3, 9c4e1a7b2d65), empty upgrade/downgrade. Now exactly one head: c5e7a9b1d3f2.

## Fixes after the merge (ragops UI bugs surfaced by Docker CI)
- RunBanner prop typed RagRun<object> (tsc TS2322 in ConversationsTab/EvaluationPanel).
- RagOps.test.tsx: section switcher is role=radio (SegmentedControl), not button; wait for async endpoint options in the playground test.

## Checks
- Diff vs enterprise: 0 control bytes, 0 conflict markers, changed JSON loads, changed .py parse (ast).
- llmbase-ci1 (tsc stopped the chain): tsc errors in ragops files (fixed above) plus 4 in untouched files.
- llmbase-ci2 (tsc; eslint; vitest, run separately): TSC_RC=2 only from files this merge does not touch (connectionForm.helpers.test.ts, EvidencePanel.tsx, LabelingProject.tsx x2: pre-existing on the enterprise base); ESLINT_RC=1 (no-undef window/setInterval etc., unrelated config issue, pre-existing); vitest 21 passed / 5 failed (test bugs, fixed).
- llmbase-ci3 (vitest only, after fixes): 3 files passed, 26 tests passed, 0 failed (ragops.test.ts, parseVars.test.ts, RagOps.test.tsx).

## NOT RUN / not verified
- llmbase-py1 (pytest: test_ragops_api, test_ragops_core, test_public_api, test_error_codes, mcp-server test_tools, sdk test_ragops): NOT RUN. It sat in the shared queue from 19:13 and its process had disappeared by 19:27 with no log written (never started). A stop request from another agent also arrived; it was not from the owner so I did not act on it beyond not re-queuing. The 6 pre-existing error-code failures (genai_online_*, scale_*, modes.py, recipes.py, autofe_plus.py) were therefore not re-measured; whether the merge changes them is unknown.
- Clean tsc/eslint on apps/web as a whole not achievable on this base (pre-existing errors above).
- Alembic upgrade on a real DB not executed (parse-only).
