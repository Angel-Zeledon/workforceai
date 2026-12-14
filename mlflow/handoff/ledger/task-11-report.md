# Task 11 report

Status: DONE. Branch feat/studio-v2-t11 in .worktrees/sv2-t11.

## What landed
- Merged feat/profile-signals-and-task-detection (no conflicts). The WIP was already complete: profile_signals.py (duplicate columns, leakage, class balance, quality score, suggested_task + reason), wired into dataset_profile (optional target_column, resolved from experiments otherwise) and recommendations.
- Profile cache is keyed by (stamp, sample_rows, target) for both upload and remote sources (already in the WIP; covered by test_profile_cache_is_keyed_on_the_target).
- Web: DatasetExploreModal compared 0-1 fractions to 80/50/20 and displayed them without *100 (roleHints leak?/sparse, health tile, MissingBar, detail stats). All fixed. New DatasetExploreModal.test.tsx (fails on old code, passes now). DatasetProfile TS type extended with the new optional fields.
- Existing WIP tests cover each rule (leak, duplicate columns, imbalance, regression/binary/clustering/time-series, API fields).

## Tests
- API: test_profile_signals, test_profile_signals_api, test_recommendations_api, test_data_sources_uploads_api: all pass (earlier "E" errors were from another agent killing pytest processes). ruff check/format clean.
- Web: typecheck, lint clean; vitest 132/133 in the full run, the single failure (PipelineStudioList) passes in isolation (load flake).
- Full server suite NOT run (controller ruling); runs on the integrated branch.

## Release notes entry
- ADDED (api): dataset profile now returns deterministic quality signals with an optional target_column: duplicate-column groups, feature-target leakage warnings (correlation / mutual information, naming column and statistic), class balance, a 0-100 quality score with component breakdown, and a rule-based suggested_task with one-sentence reason. No LLM. Profile cache is keyed by target.
- FIXED (web): DatasetExploreModal compared fractional missing/cardinality values against percent thresholds; sparse/leak hints and missing displays now correct. TESTS: added DatasetExploreModal.test.tsx.

## Fix round 1
Changes (profile_signals.py unless noted):
1. datetime_like_columns: probes first 100 non-null values (date-ish + parse) before a full check; suggest_task only scans when the frame has exactly 2 columns.
2. leakage: new leakage_signals_with_meta (leakage_signals wraps it). Deterministic seeded sample to <=50,000 rows (stratified by target for discrete targets), features capped at 200 (highest non-null count first); profile gains leakage.sampling {rows_total, rows_used, sampled, features_eligible, features_scored, feature_cap, capped} (data_sources.py). Wide test: 60k x 300.
3. _discretise: datetime features and datetime targets skipped; non-numeric series lumped to top 50 levels + "other"; numeric already frequency-binned (qcut).
4. _association: Pearson only if target is continuous or binary (pearson_ok); integer-coded multiclass uses NMI. Test added.
5. suggest_task constant target: task None with reason (test updated).
6. Cache-test comment corrected.
7. apps/web/package-lock.json restored to d8967c95; npm ci --dry-run, typecheck, lint pass.
Commands: ruff check/format on touched files: clean. pytest test_profile_signals.py: 38 passed. pytest test_profile_signals_api.py + test_recommendations_api.py: 23 passed.
Note: running test_profile_signals.py and test_profile_signals_api.py in one pytest process errors in the API fixture ("table users already exists", test-order pollution, present before this round); run them as separate invocations. Full suite not run.
