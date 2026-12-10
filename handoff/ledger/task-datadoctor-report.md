# DATADOCTOR report (2026-12-07)

Branch feat/studio-v2-datadoctor, worktree sv2-datadoctor, final head da44a7e5 (on top of 566ca6b1).

## Built (matches design-datadoctor.md, nothing found missing)
- API: GET /data-sources/{id}/doctor, POST/DELETE .../doctor/dismissals, rate limit, caps, cache, 3 new coded errors (en+es); module data_doctor/ (checks.py 17 checks, cache.py); migration e8b2c4d6f1a3 on head c5f1a8d3e7b9 (single head).
- Web: components/doctor (DataDoctor, text, state), placed on data source page, pipeline Data stage, Train step; flow bar problem state; fixes via preflightFixes.applyFix (add_step, set_class_weight added); help/data.json + data.json + errors.json en+es.
- MCP tool check_dataset, SDK client.datasets.doctor(), public docs en+es.
- This session: fixed a real bug (a column that is filled for one outcome and empty otherwise has one distinct value, so it was skipped as "constant" and after_outcome never fired). Commit da44a7e5.

## Verification (VPS)
Earlier r2/r3 runs were killed; on 2026-12-07 the owner paused all VPS test runs (StockAI load), so vpsci could not finish.
- dd-py-r4 on da44a7e5: test_data_doctor.py 25 passed; test_data_doctor_api.py 5 passed; test_error_codes.py 7 passed; sdk-python test_resources.py 21 passed.
- packages/mcp-server/tests/test_tools.py: 31 failed, 4 passed. Failures are KeyError in fixtures and hit pre-existing tools too (describe_dataset, list_projects, predict...), so most likely a runner/environment issue (vpspy PYTHONPATH/deps for that package), NOT confirmed. check_dataset MCP tests NOT VERIFIED.
- vpsci ALL (tsc + eslint + vitest incl. DataDoctor.test.tsx): NOT VERIFIED on the final head (never completed; runs terminated, then pause notice). Web code has not been type-checked or tested on the VPS at all after the previous agent's work.

## Owner should know
- Not done/product gaps (by design): no one-click fix for time ordering or duplicate rows (no pipeline step exists).
- Blockers never disable Train; dismissals are per user, with reason.
- When VPS runs resume: vpsci ALL, and mcp-server test_tools.py with the mcp-server and sdk-python dirs on PYTHONPATH (a modified runner was used: it still failed).
