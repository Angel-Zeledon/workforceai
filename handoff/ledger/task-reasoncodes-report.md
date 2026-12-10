# WAVE10-REASONCODES report

Branch `feat/studio-v2-reasoncodes` (from int20 `1a8672bb`), worktree `.worktrees/sv2-reasoncodes`.
Commits: `4ee17489` (backend, MCP), `5012dd69` (web, i18n, help, docs, release notes), plus a one-line import fix.
Design note: `design-reasoncodes.md` (this folder).

## Built
- Backend `pycaret_server/reasoncodes/` (table, engine, select, service, stability, notice), router `api/reason_codes.py` (tag `reason-codes`, registered in `openapi.py`), model `DeploymentReasonCodes`, migration `a7c3e9b1d5f2` (after `f1a3c5e7b9d2`), config caps, scopes, audit body skip, 15 en+es error codes.
- Table: en+es texts, editable, deterministic keyword suggestions (no LLM), protected-looking inputs suggested as not allowed, versioned.
- Reasons: Shapley (sampled permutation), one-at-a-time, points-below-max, vs holdout baseline (approved or all); only pushes toward the adverse answer, ranked, top N (default 4); not-allowed and unmapped inputs never returned and surfaced as exclusions; flagged when the model uses them.
- Outputs: predict response (`reasons`, `reason_codes`), batch files, scheduled lists (columns), CRM hook (`service.flatten`/`crm_fields`; no CRM module on the base), printable en+es HTML notice (no stored personal data, CSP locked).
- Stability check on holdout: code frequencies, dominant-reason warning, no-reason rate, near-identical-row twin agreement, protected drivers.
- Cap/timeout: `reasoncodes_max_evals`, `reasoncodes_max_seconds`; clear errors `reasoncodes_too_costly` / `reasoncodes_timeout`; batch/scheduled fail with a code rather than emit denials without reasons.
- MCP read tool `get_reason_codes`. UI card `ReasonCodesCard` on the deployment overview (editor, preview, check, notice dialog, HelpTips, en+es).
- Docs en+es: new "Model validation" nav section, `validation/reason-codes.mdx`; `mcp/server.mdx` row; release-notes entry.
- Tests: `services/api/tests/test_reasoncodes.py`, mcp-server test, vitest for card and helpers.

## Submitted
`reasoncodes-py1` (test_reasoncodes, test_error_codes, test_public_api, mcp-server test_tools) and `reasoncodes-ci1` ALL. Results not read yet.

## Not verified
Nothing has been executed locally. Assumptions to check in the runs: stored pickle loading path in tests, `Trial.fitted_pipeline_id` fallback, scope parametrization in test_public_api, vitest/typecheck/lint/build of the new web files (select `aria-labelledby`, Checkbox role, typed i18n keys incl. dynamic `t()` keys), docs sourceHash check, release-notes placement.

## Not done
LLM advisory draft (table suggestions are keyword-only), real CRM push, binary PDF (print to PDF from HTML), regression/multiclass, text/image deployments, challenger-answered requests (return a clear error).
