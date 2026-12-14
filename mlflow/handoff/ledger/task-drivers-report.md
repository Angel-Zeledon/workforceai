# task-drivers report (2026-12-07)

Branch feat/studio-v2-drivers (worktree sv2-drivers), 3 commits on main 2b5700de. Design: design-drivers.md.

Built: deterministic key-driver analysis (pycaret_server/drivers/analysis.py), narrative with template en/es + LLM rewrite through LLMRouter with number verification (narrative.py), saved summaries with timetable + email (digest.py, table driver_digests, migration d6a4c8e1f3b5), API (api/drivers.py), web tab "Why it changed" on the data source page (components/drivers), en/es strings and HelpTips, error codes en/es, API docs section, demo restrictions.

NOT VERIFIED: VPS runs were submitted (labels drivers-py1: test_drivers, test_error_codes, test_public_api, test_demo, test_migration_text_revisions; drivers-ci1: vpsci ALL) but both local vpsfetch pollers were reaped for low memory, so no results were read. The runs may have finished on the VPS: read /opt/mlflow-es/log-drivers-py1.txt and log-drivers-ci1.txt (do not resubmit the same labels). Nothing was run locally except a pandas smoke of the analysis.

Not done: chat-with-data integration (chatdata branch not in main), rate/mean metrics, drift/prediction lines in the summary, plan limits for digests.

## Update after first VPS results (controller)
drivers-py1: test_drivers 40 passed, error_codes 7, demo 37, migration 4; test_public_api 1 failed (new "drivers" OpenAPI tag had no description). drivers-ci1: TSC 2 / ESLINT 1 (unused Sigma import) and 1 vitest failure (the raw sigma character in the source chip). Fixed in commit "fix(drivers): OpenAPI tag description, translated source chip icon": tag description added in openapi.py, chip now renders the Sigma icon.
Resubmitted: drivers-py2 (test_public_api.py, test_drivers.py) and drivers-ci2 (ALL). Results NOT read (no polling, per instructions): read /opt/mlflow-es/log-drivers-py2.txt and log-drivers-ci2.txt. The superseded runs drivers-py1/ci1 are finished.

## Security review fixes (commit "fix(drivers): apply the SQL-source read rule...")
- MUST: GET /driver-digests/{id}, run-now and delete now run the same source check as analyze (SQL sources need a SQL-capable role); the workspace list filters out digests on SQL sources the caller cannot read.
- SHOULD: link stripping (clean_text + plain_text) on every cell-derived label in the template text and LLM facts, so mail carries no raw URLs; scheduler jobs are removed when a data source or workspace is deleted (digest.unschedule_where).
- Tests added in test_drivers.py (SQL hiding, link stripping, job removal). Web did not change, so no drivers-ci3.
- Submitted drivers-py3 (test_drivers.py, test_error_codes.py). drivers-py2/ci2 were still queued, not resubmitted. No results read (no polling): see /opt/mlflow-es/log-drivers-py3.txt, log-drivers-py2.txt, log-drivers-ci2.txt.
