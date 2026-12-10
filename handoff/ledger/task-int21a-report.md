# INT21a report (branch feat/studio-v2-int20, worktree .worktrees/sv2-int20) — STOPPED EARLY by controller

HEAD = **622b4f92**. Worktree clean, everything committed. Not pushed, main not touched, nothing deployed, no tests run (owner: tests at the end).
Static checks after every merge (scratch check.py): ast.parse of changed .py (warnings as errors), json.load of changed .json, no conflict markers, no control bytes, alembic single head/root/no duplicate ids — all OK at 622b4f92.

## DONE — merged into int20 (one merge commit each)
| branch (tip) | merge commit | conflicts / resolution |
|---|---|---|
| onboard (ae0d4bf5) | 3698d1de | help/workspace.json en+es key merge; docs/revamp reverted |
| backtest (c0a201d9) | 6bda7134 | errors.json key merge; demo.py int20 license billing text + _BACKTEST; TrialDetail uplift preferTreatment + Backtest tab |
| crmsync (9ea624da) | 18c141d4 | app.py gains + crm_push routers; errors/help-deploy key merge; test_crm_push migration test now "single head + revision on the line" |
| statuspage (5541de04) | ba5d804c | nav.json key merge; docs/revamp reverted |
| metrics (96ef5386) | 2a09a4a6 | demo.py +_METRICS; MCP test READ_ONLY union; nav.json key merge; docs/revamp reverted |
| llmconf (c71aeaa8) | 39ccc836 | errors/help-data key merge; docs/revamp reverted |
| wsowner (2f547f61) | 75f4c125 | workspaces + help/workspace key merge; docs/revamp reverted |
| klaviyo (da7c56e6) | 7b9b9ebc | none (crmsync already in) |
| valreport (696ca253) | ead9c9c9 | MCP server.py/README/tests: both sides' tools kept (hand-rebuilt overlapping hunk; ast OK) |
| validator (95b249bc) | 622b4f92 | docs nav: ONE "Model validation" section (validation-report + independent-validation); WorkspaceSettings owner card + validation card; MCP README rows union; es mcp/server.mdx re-stamped (en+es both have all rows) |

JSON conflicts were resolved with a 3-way key merge from index stages; no key changed on both sides in any file.

## Migration chain (single head a7d3e9c1b5f4)
f1a3c5e7b9d2 <- f7d3b9a5c1e8 (crmsync) <- a7c3e9d1b5f2 (statuspage) <- a7c3e1d5b9f2 (metrics) <- a7d3e5f1b2c4 (llmconf) <- a7c3e9b1d5f2 (wsowner, keeps its id) <- b7d2e4f6a813 (valreport) <- **a7d3e9c1b5f4 (validator) = HEAD**. 76 revisions, one root.

## NOT DONE — not merged (merge was aborted when the controller said stop)
- **reasoncodes** (b70c82e8): attempted, aborted mid-resolution. Known conflicts: mcp server.mdx en/es (+ sourceHash restamp), nav.ts (it uses section id `validation` with slug `validation/reason-codes` -> fold into the `model-validation` section items), deploy/errors/help-deploy JSON en+es (key merge), MCP README/test_tools (union; add 2 blank lines between the concatenated test functions), db/__init__.py (ValidationReport + DeploymentReasonCodes, import and __all__), db/models.py (two new classes, keep both). **Migration id collision**: reasoncodes a7c3e9b1d5f2 == wsowner -> give reasoncodes a new id (rename file 20261209_1000_a7c3e9b1d5f2_reason_codes.py + revision), down_revision = current head. Revert its docs/revamp edit.
- **fairness2** (29391996): not started. Migration d3a5c7e9b1f2 to re-chain; also creates the "Model validation" nav section (fold in).
- **evidence** (5a86b02a): not started. Migration e7c3a9b1d5f2 to re-chain; nav section; revert docs/revamp edit.

## Integration items TODO (none done except where noted)
1. Alembic: DONE for merged branches; pending for reasoncodes (new id), fairness2, evidence.
2. docs/revamp reverted for merged branches; release notes collected in LEDGER/release-notes-int21.md (onboard, statuspage, metrics, llmconf, wsowner, reasoncodes, evidence). Still to draft: notes for backtest, crmsync, klaviyo, valreport, validator, fairness2.
3. Hash chains (validator `validation_events` vs evidence audit chain): NOT DONE (evidence not merged).
4. Evidence providers for valreport/validator/fairness2/reasoncodes/backtest: NOT DONE.
5. reasoncodes.service.flatten -> crm_push fields: NOT DONE.
6. backtest PR-AUC/positive class -> evalfix helpers: NOT DONE (backtest/scoring.py still local).
7. nav.ts: one Model validation section so far (2 pages); openapi tag descriptions, errors.json union (done by key merge), MCP list union (done for merged), evaluation limits, webhook catalog: not re-audited.
   Note: MCP TOOL_SCOPES has no entries for metrics' list_metric_definitions/get_metric_definition (as on the metrics branch) — check in tests.
8. Plan-wording sweep on the merged branches: NOT DONE (demo.py kept int20's license wording over backtest/metrics' "Contact sales" text).
9. Validator gate on wave8/9 promotion paths (backtest POST /backtests/{id}/retrain starts a run, no auto-promotion; crmsync none): NOT audited.

## Risks for the final test campaign
- Nothing here has ever been tested together; every branch was "first run unverified" (valreport, validator, fairness2, evidence, reasoncodes, metrics, llmconf, wsowner never ran).
- Onboard makes the sidebar 8 items; statuspage adds footer links — Layout/legal-footer tests.
- wsowner: existing tests that remove/demote a workspace creator via members API may now 409.
- llmconf renames extract output column `<p>confidence` (breaking).
- MCP test_tools READ_ONLY set and server tool count changed by 4 branches.
- valreport/validator TS never typechecked.
