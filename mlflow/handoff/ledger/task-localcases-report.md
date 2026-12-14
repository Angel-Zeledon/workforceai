# Task LOCALCASES: five new ready-made use cases

Branch feat/studio-v2-localcases, worktree C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\sv2-localcases.
Final commit 26780683 (commits 75fe864d, 1fa18336, 91fc5917, 26780683).

## What was built
- Five new cases, each with a seeded synthetic dataset (fixed seed, generator in services/api/pycaret_server/use_case_data.py, CSV committed under datasets/, under 3,000 rows each):
  1. store-daily-forecast (time series, daily, 731 rows): festivo_espana, festivo_mexico, fin_de_semana flags; metric MASE.
  2. invoice-late-payment (classification, 2,500 rows): target retraso_mas_30d; metric AUC.
  3. absence-forecast (regression, 1,800 rows): target dias_ausencia_proximo_mes; metric MAE. Features are work-related only (department, contract, shift, workload, overtime, absence history, holidays owed, training). No age, sex, health, family or origin columns.
  4. restock-units (regression, 1,648 rows, 16 products x 103 weeks): target unidades_a_reponer_proxima_semana; metric MAE.
  5. survey-recommendation (classification, 1,500 rows): numeric survey answers, target recomendaria; metric AUC.
- Each case has en+es text (including column meanings, step reasons, and a new `result_use` field "what to do with the result").
- `result_use` is a new response field on GET /use-case-templates, also filled for the original eight cases (en+es), shown as a new section in the gallery detail panel (new i18n key `useCases.detail.result`, en+es).
- Gallery icons added (CalendarDays, Receipt, UserX, PackageCheck, Star).
- Tests: test_use_case_cases.py and test_use_case_templates.py now cover 13 cases (the same parametrized tests as the originals, including the end-to-end train and the full-sample score-range test).

## Final checks (VPS, committed HEAD 26780683)
- pytest, via LEDGER/vpspy.sh: test_use_case_templates.py 19 passed; test_use_case_cases.py 95 passed, 3 skipped; test_error_codes.py 7 passed.
- Web, via LEDGER/vpsci.sh ALL: tsc 0, eslint 0, vitest 205 files / 1845 tests passed.

## Score ranges (measured on the VPS full-sample slow test)
- store-daily-forecast MASE: observed 1.13 to 1.54, documented range (1.0, 1.6).
- invoice-late-payment AUC: observed 0.62 to 0.66, documented (0.55, 0.72).
- survey-recommendation AUC: observed 0.65 to 0.74, documented (0.6, 0.8).
- absence-forecast (0.6, 1.1) and restock-units (5, 15) passed on the first try; kept as set.

## Not done / not verified
- No design note (skipped per instructions). No release-notes entry: CLAUDE.md forbids edits under docs/revamp/.
- The 3 skipped tests were not individually identified. Likely the anomaly case (optional pyod) and the unsupervised slow-test skips, but this was not checked.
- The daily-sales holiday lists are fixed-date approximations: moving holidays (Easter, "first Monday of February") are omitted, and this is stated in the code comment.
- Finding: the existing generator (_blank on pandas 3 string columns, e.g. canal_alta in caso_abandono) fails on pandas 3. Local generation of the new files worked by casting text columns to object. The existing files were not regenerated. The VPS test test_committed_file_is_what_the_generator_writes passed, so the committed bytes match.
- Commit trailer used Co-Authored-By: Claude Haiku 5.5 (the attribution given in the session), not the Opus line in brief-common.md. Please confirm which one you want.
- Verification ran with LEDGER/vpspy.sh and vpsci.sh (the v1 scripts you named), not vpspy2/vpsci2 from the brief.
