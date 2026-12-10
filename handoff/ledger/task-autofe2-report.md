# task-autofe2 report (2026-12-07)

Branch feat/studio-v2-autofe2, worktree sv2-autofe2, based on INT19 (3424da9b). Head 3497fa24 (3 commits). Nothing pushed.

STATUS: submitted afe2-py1 and afe2-ci1, awaiting controller. NOTHING WAS RUN LOCALLY, so none of it is verified.

## Review SHOULD items
1. Sample before loading: `autofe/service.load_frame` now returns `(sample, total_rows)`. csv_upload and parquet_upload are streamed in 50k-row chunks and reservoir-sampled (seeded, uniform; `reservoir_sample`), so the full table is never in memory. Other drivers still call `read_full`, which is already capped by `sql_query_max_rows` / the upload cell cap; the result is sampled right after. `search(..., rows_total=)` keeps the true dataset size in the result and notes. Model fits are limited to 2 threads (threadpoolctl).
2. Time budget: a deadline check runs before every fold, including baseline and first candidate. Baseline overrun raises the existing `autofe_baseline_failed` (reason: budget ran out). A candidate (or combined run) that overruns is reported as `skipped` (existing `skipped_budget` explanation), not as an error.
(SHOULD 3 race on active_job and 4 error text echo were not asked for and are untouched.)

## New (from the "not done" lists)
- Steps: `numeric_transform` (signed log / sqrt) and `quantile_binning` (edges from training rows, 2..20 bins). Both ONNX-exportable (handlers added).
- Candidate kinds: `product` (top-k pairs), `log_scale` (|skew| >= 1, top 3), `binning` (top relevant numerics), `target_encoding` (existing out-of-fold encoder, only two-class / numeric targets; ONNX already supported). KINDS, round-robin order and `autofe_onnx` kind map updated. Hard candidate cap unchanged (60).
- Each candidate has `why` (one sentence). Web shows it localised per kind (en+es `autofe.why.*`) with a new HelpTip `studio.autofeWhy`; titles for the 4 new kinds in en+es.
- Already existed and kept: date parts + cyclical, days since, group mean/count (fitted per fold), frequency, missing flag, text length, ratio/difference. Predict-time replay is automatic: every candidate is a pipeline step (test `test_every_new_step_replays_on_unseen_rows`). ONNX or coded refusal per step: `onnx_blocker` plus candidate `onnx_supported/onnx_reason`.
- Docs: Pipeline Studio guide section en+es (stamped), release note.

## Tests added
Engine (packages/engine/tests/test_autofe.py): budget covers baseline / first candidate, signed log/sqrt, binning edges + validation, product helps a product target, group mean helps, out-of-fold target encoding helps and an id column cannot cheat, new kinds proposed (and no target encoding for multiclass), replay on unseen rows. API: reservoir sampling, big CSV sampled without `read_full`, new kinds in limits. ONNX: 3 new parity cases x classification/regression. Vitest: why line for new kinds.

## Things to watch when the logs arrive
- Controller's pytest list names `services/api/tests/test_autofe.py`, which does not exist; the engine test is `packages/engine/tests/test_autofe.py` (not in afe2-py1). Run it too.
- "Must help" tests (group mean, target encoding, product) use synthetic data with strong signal but I could not iterate; if one fails it is probably the gain threshold, not the code.
- Date parts: the baseline auto-prep already expands dates (year/month/day/dow), so date_parts mainly adds cyclical and weekend flags; no "y depends on month helps" test for that reason.
- Log/sqrt gains are usually neutral for the tree baseline model (monotone transforms); the candidate is kept for linear models and explained as such.
- API/ONNX test files touched: test_autofe_api.py, test_autofe_onnx.py.

## Update (afe2-py1, afe2-ci1 green; afe2-eng1 had 1 failure)
afe2-eng1: only test_out_of_fold_target_encoding_helps_and_an_id_column_cannot_cheat failed: the frames had only a categorical/text column, so the baseline had no features (ValueError, autofe_baseline_failed). Fix: both frames got a numeric noise column (assertions unchanged). Submitted afe2-eng2 (packages/engine/tests/test_autofe.py); awaiting controller. The gain assertions in the other new engine tests passed.
