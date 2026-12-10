# POL-C2 report (branch feat/studio-v2-polc2)

All 13 items done (C2-1..C2-13).

Commits (oldest first): 1ca1eba9 (C2-1), 04c41da6 (C2-3 server), b3edecec (C2-2/3/4), 1b583ee5 (C2-7), 89c57281 (C2-6 error_code+params on run/trial rows, FailureNote), fc688cd3 (C2-5/8/11/13), a7dcade9 (C2-9), 23007b34 (C2-10), 34c71c21 (C2-12 + rest).

Tests:
- web typecheck: clean.
- web lint: 2 errors (api/errors.ts:80 unused `_c`/`_m`) + 1 warning (AlgorithmTuning.tsx) in files this branch does not touch; none in touched files.
- vitest (8 files: EventLogDrawer, EventLogDrawer.a11y, FailureNote, ExperimentConfigForm, AlgorithmsStep, TrialActionDialog, runs.i18n, runResults.helpers): all pass after fixing 2 stale assertions in EventLogDrawer.test.tsx (raw English now asserted inside collapsed details; cap-notice regex accepts "1,000"). Cap test renders 1000 rows in jsdom and takes ~17s (timeout raised).
- API: test_failure_codes.py 12 passed. ruff check (one import-order fix) and format applied to touched Python.

Leftovers: no browser/visual check done; the WS-token-in-URL note is SEC's; native confirm not involved here. Cap test is slow.
