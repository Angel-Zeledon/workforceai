## Task 11: API — dataset quality signals and task suggestion

**Context.** Branch `feat/profile-signals-and-task-detection` (WIP commit
`37e179f6`) holds `services/api/pycaret_server/api/profile_signals.py`
(~900 lines of pure functions: duplicate columns, leakage vs target, class
balance, quality score, deterministic task suggestion), its wiring in
`api/data_sources.py` / `api/recommendations.py`, and two test files. It was
never finished. See `docs/superpowers/specs/2026-08-11-product-gap-analysis.md`
§1b, §2 and Tier 1 item 2 / Tier 3 item 7 for the intended behaviour.

**Do:**
1. `git merge --no-ff feat/profile-signals-and-task-detection`; finish it so
   the profile response (with an optional target) carries: duplicate-column
   warnings, leakage warnings (feature-target correlation / mutual information
   above the module's thresholds, naming column and statistic), class balance
   for discrete targets, a 0-100 quality score with its component breakdown,
   and `suggested_task` + one-sentence `reason` (rules in the gap analysis
   Tier 3 item 7). No LLM anywhere.
2. Make sure the profile cache is keyed by target (a profile computed without
   a target must not be served for a request with one).
3. Fix the two unit bugs in `apps/web/src/components/DatasetExploreModal.tsx`
   (around lines 97 and 100: fractions compared against 80 and 50) and add the
   missing `DatasetExploreModal.test.tsx` that would have caught them.
4. Tests: every rule has a pure-function test with a hand-built DataFrame
   (a leaking column, two identical columns, a 94/6 target, a continuous
   target gives regression, a 2-value target gives binary classification, no
   target gives clustering); API test that the profile endpoint returns the
   new fields.
5. Release-notes entry text in the report (do not edit docs/revamp).

---

