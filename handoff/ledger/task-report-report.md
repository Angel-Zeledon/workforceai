# Task report: REPORT ("Report for my boss")

Branch `feat/studio-v2-report` (worktree sv2-report). Nothing pushed. Commits: api (f34ed62b), web (02e35630) plus a one-line TS fix.

## Backend
- `GET /api/v1/runs/{run}/trials/{trial}/report.pdf?lang=es|en` in `api/model_report.py` (tag runs, registered in app.py). Same access as viewing the trial (`_trial_access`, viewer). 409 `trial_not_finished_no_report` if the trial has not succeeded. Rate limit per user (`rate_limit_model_report`, 20 per 600 s, settings), holdout work bounded by `model_report_timeout_seconds` (25 s, thread + timeout; on timeout the diagnostics sections are simply omitted), PDF capped at 6 pages / 2 MB. New error codes added to web `errors.json` en/es.
- PDF stack: reuses the hand-written PDF primitives of `academy/pdf.py` (Helvetica, WinAnsi; no new dependency). New `model_report/pdfdoc.py` (A4 multi-page flow: headings, paragraphs, bullets, key/value, bar chart, footer with disclaimer and page numbers), `facts.py` (reads stored data), `text.py` (fixed es/en templates, no LLM). Brand = `settings.app_name`.
- Data used: trial metrics, baseline trial metrics (same run), stored explain (permutation importance, overfit signal), run snapshot (target, setup_params fold/train_size, pipeline_spec_steps), the run dataset (rows, columns, date range, class balance, leakage/imbalance warnings via the existing `_compute_dataset_profile`), and the fitted pipeline on the re-derived holdout for: confusion in words (per-class "finds N of 100 / misses M", precision), weakest segment (top-importance column), feature direction (rank correlation with the model answer, numeric features, regression and binary classification only).
- Sections omitted when no data (clustering/no explain/no steps/no baseline) and listed in a closing "Sections not included" block. Static advice (drift, human review for decisions about people) always present.
- Not legal/financial advice footer on every page.

## Web
- `ModelReportButton` (button "Report for my boss"/"Informe para mi jefe", language select es/en defaulting to UI language, spinner while generating, inline alert on failure, HelpTip `runs.modelReport`), placed on trial detail and the best-model card of the Results list (also used by the pipeline Results stage via `RunLeaderboard`), plus a "Report for my boss (PDF)" entry first in the download format menu of every model row. Uses the existing downloads tray (progress/retry/cancel). en+es i18n.

## Tests
- `tests/test_model_report.py` (9 passed): classification es + en text snapshots, regression (units, baseline), clustering without baseline/explain, missing explainability, no metrics, permissions (viewer ok, outsider, anonymous 401, bad lang 422, 404), rate limit, few rows / leakage / page bound. `test_error_codes.py` 7 passed.
- Web: `ModelReportButton.test.tsx` (4 tests), RunResults, HelpTip and i18n suites: 76 passed on the VPS; eslint clean.

## Notes / limits
- Visual check: no PDF rasterizer exists locally (no fitz/pdfium/poppler; headless Edge/Chrome and the pdf-viewer MCP could not open it), so the sample `qa-shots/report-es.pdf` (synthetic facts, es) was verified through text extraction and page structure only, not by eye. Please open it once.
- Footnote: the trial detail button cannot know the trial status (not in that response), so an unfinished trial returns the 409 message in the tray.
- test_public_api was started; result in the final message if it finished.
