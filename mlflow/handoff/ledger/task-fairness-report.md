# Task report: Fairness (branch feat/studio-v2-fairness)

Design: design-fairness.md. Worktree sv2-fairness.

## Built
- `services/api/pycaret_server/fairness/` (numpy / pandas only, no new dependency): `metrics.py` (group metrics, disparity measures, verdicts, grouping with automatic age bands, per-group-threshold what-if), `proxies.py` (Cramer's V, correlation ratio), `analysis.py` (orchestration on the run's holdout, warnings, mitigations).
- `api/fairness.py`: `GET` and `POST /runs/{run}/trials/{trial}/fairness` (POST editor, rate limited, 1 to 5 attributes). Stored on new column `trials.fairness`, migration `c5f1a8d3e7b2` on head `b3e7c1a9d5f2`. Three new error codes, en + es.
- PDF: section "Equidad entre grupos / Fairness between groups" (`model_report/text_fairness.py`), only from the stored JSON, EU AI Act note.
- Web: "Fairness / Equidad" tab on the model page (`components/fairness/`), en + es copy, ten help tips.
- MCP: `check_fairness` tool (scope write); README row.
- Tests: `services/api/tests/test_fairness.py` (hand-computed metric values, small groups, TPR cell minimum, grouping, what-if, proxies, API, errors, rate limit, PDF es/en), `FairnessPanel.test.tsx` (4 + 1), MCP `test_check_fairness_posts_columns_and_summarises`.

## Verification (VPS, committed HEAD)
- pytest (commit 1e84bbd3 code, unchanged Python since): test_fairness.py 16 passed, test_model_report.py 19 passed, test_error_codes.py 7 passed.
- vitest ALL on 48e8286e (fairci7): tsc 0, eslint 0, 206 files / 1850 tests passed. (Earlier run found one catalogue test failing on an empty string; fixed. fairci5/6 had connection resets, no result.)

## Not done or not verified
- MCP package tests (`packages/mcp-server/tests`) were not run: the VPS pytest script does not put that package on the path. The new tool test and the updated tool-catalogue sets are unverified.
- Migration was not run on Postgres (written with batch_alter_table; only the SQLite test database ran it through the app fixtures).
- Visual check in the browser (375 px, dark) not done.
- `explain_run` was not extended (it is strictly read-only on stored data); `check_fairness` is a separate tool.

## Decisions for the owner
- Thresholds are common screening defaults (parity diff 0.10/0.20, four-fifths ratio 0.80/0.60, equal opportunity and odds 0.10/0.20, error gap 0.05/0.10), not legal limits. Groups under 30 rows are never compared.
- Per-group thresholds are only simulated (`applied: false`) with a legality warning; nothing applies them.
- Demo accounts may run the analysis (computation on their own model, no external effect).
- Comparison is highest vs lowest group, not against a chosen reference group.
