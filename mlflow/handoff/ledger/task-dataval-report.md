# WAVE11-DATAVAL report

Branch feat/studio-v2-dataval (worktree .worktrees/sv2-dataval), base int20 dc771df7. Commits 13802a49 and 30e8e8c7. Not pushed.

## Built
- Validation suites: 10 rule types, suggest from profile, per-rule pass/warn/fail, history, per-stage off/warn/block (ingest, refresh, train, batch_score, schedule), scheduled kind `data_validation`, alerts via webhooks + email (on status change only).
- Immutable dataset versions: parent_id, source_kind, immutability guard, list/detail/diff by key (schema, stats, rows added/removed/changed). Migration f3d7b1a9c5e2 (after f1a3c5e7b9d2).
- Lineage graph from FKs + Lineage edges, impact analysis.
- API tags data-validation / data-versions / lineage-graph; Python client `data_quality`; 4 MCP read tools.
- UI: Checks and Versions tabs on the data profile, Impact card in Lineage; en+es; HelpTips <= 320.
- Docs en+es (guides/data/data-quality.mdx), release-notes entry, 14 error codes en+es.
- Caps: evaluation 10 suites (402), 50 runs/day (429). No plan gating.

## New dependencies
none.

## Decisions
- Block holds a refreshed version only when a prior version exists.
- Uploaded-file batch scoring is not gated.
- Gates skip silently when the daily cap is exhausted; they never fail a refresh/run on validation errors (status `error` recorded).
- Regex guard (length cap, nested quantifiers refused) plus row cap `validation_max_rows`.

## Not done / not verified
- NO test was run (owner: "haz las pruebas al final"). Only ast.parse of all 46 changed files, json.load of locales, control-char scan: all clean.
- Written, unrun: services/api/tests/test_dataval.py, test_dataval_rules.py, SDK test_data_quality_endpoints, MCP test, vitest DataVersionsPanel.test.tsx. Expect first-run fixes in these (fixtures copied from test_data_refresh; assertion details on diff/impact payloads).
- No vitest for DataValidationPanel; typecheck/lint/build of apps/web not run; `?tab=checks` deep link assumes useUrlTab reads `tab`.
- Docs not registered in any nav index (none found checked); not built.
