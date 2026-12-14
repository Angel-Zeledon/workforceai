# Task 17 re-review (fix round 1): Approved

1. Hidden tuning dropped: AlgorithmCard useEffect strips entry.tuning when tuningDisabledReason is non-null; loading state returns null so valid configs are untouched. Test covers manual-all-searchable -> None checked, payload without tuning. OK.
2. Empty search space: orchestrator checks tune_result.search is None (matches engine's no-search-space return), records _tuning_skipped, no _tuning. Tested. OK.
3. Sampling test asserts bounds, log-uniform spread, int endpoints. OK.
4. Catalogue failure: loadFailed arg -> reason; tested. Closed-card no-fetch tested (fetch count 1 across collapse/expand). OK.
5. Limits: server tuning_limits.py used by validator and orchestrator; web constants mirror (500/1-200/2-10/10/5). Engine default 500 has a sync comment (acceptable). OK.

Verification: eslint clean on AlgorithmTuning/AlgorithmCard/helpers; AlgorithmsStep.test 24 passed; api tuning tests 11 passed.
Minor (non-blocking): web constants are mirrored by comment, not generated; a tuning chosen on a card that never loaded its catalogue is only caught server-side (422), which is acceptable.
