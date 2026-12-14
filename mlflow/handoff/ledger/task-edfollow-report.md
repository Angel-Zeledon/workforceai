# task-edfollow - editor follow-ups + RANKFIX leftovers

Branch feat/studio-v2-edfollow (worktree sv2-edfollow), from e882bf73. 4 commits (7ce822ab, 55b18ab7, 287a404d, 1b69e4e0). Not pushed.

## Done (each with tests)
- Review 1: a text operation swapped into a shared step is now one swap per column (no two-column tfidf).
- Review 2: swapping into an operation that replaces the column (ordinal -> one-hot, fill -> remove column, also a whole-step edit saved from the editor) drops that column from later steps; undo notice already existed. `replaceOperation` / `replaceStep` take an optional catalog.
- Review 3: new problem kind `components` (PCA keeps more components than columns), en/es text; shows when a column is removed from the PCA.
- Review 8: viewers (project role known and can_edit false) get a read-only editor: everything disabled, Save off, note at top, Train off with "Only project editors can train". Unknown role keeps the editor usable (the API still refuses), so tests/pages that do not mock the role are unchanged.
- Review 9: the board also treats the auto-detected date column (exactly one likely date column, same rule as the server's save check) as the date index.
- Review 10: a ticked column the dataset lacks shows as a checked box with a reason and can be unticked.
- Re-review: leave guard `staysOn` (superseded versions) only applies to Back/Forward; pushes (version picker) onto a saved-over version ask. `wanted` in StepEditor resyncs when the stored step changes underneath.
- Owner case: in the Steps list, a step with a problem shows "Quitar este paso" / "Elegir columnas" (en: "Delete this step" / "Choose columns") next to the message.
- RANKFIX: removed `custom_directions` / `plan_params.custom_metrics` and its test case. Late ensemble/tuned trials: `reconcile_run_status` on a finished (succeeded) run now re-ranks (leaderboard, ranked_by, rank, is_best) once no trial is in flight; ensemble job calls reconcile after finishing/failing. Test added.
- SDK `BatchJob.ignored_columns` (list, default []) with test.

## Tests run (one file at a time)
Python (PYTHONPATH wt engine + api, imports proven from the worktree): test_run_ranking 10 passed; sdk test_resources -k batch 2 passed; ruff check/format clean on touched files.
Web: columnBoard.helpers 59, ColumnBoard 33, PipelineStudio 44, PipelineStudio.history 11, i18n 26: pass. tsc clean, eslint clean on touched. studio.a11y: 1 failure in ExperimentConfigForm (known, untouched file).
The existing "background chip across versions" test needed one change: navigation is stubbed there, so the push to the newer version now asks and the test confirms it.

## Not done
Not run: full suite, vite build, other Python suites (test_run_ranking is the only API file run), PipelineStudio.linkedDataset. Review follow-ups 11-15 and replaceStep multi-rename in one pass stay open.

## Fix round 1 (review: CHANGES) - commits 61838b81, 8707f62a
feat/studio-v2 merged first (already up to date).
1. `_rerank_finished_run`: runs only when a succeeded, non-baseline trial with metrics has rank None; trials read ordered by rank (nulls last), created_at, id; row lock on the run (`FOR UPDATE`, no-op on SQLite). Tests: tie keeps old best, failed late trial changes nothing, legacy run keeps its ranks, anomaly keeps its best.
2. `_insert_followon_trial` (tune / bagging) reconciles the run after commit (guarded); test goes through the real method.
3. `replaceOperation` only drops later uses when the replacement is enabled (test).
4. Viewer read-only: `ColumnOpPanel` (fieldset-disabled, Done and "open step" stay) and `AlgorithmCard` now get `disabled`; PipelineStudio viewer test covers both.
Should-fix: `availableColumns` leaves out only the explicit date column; the changed "background chip" test now asserts the leave prompt.
Gate: test_run_ranking 15, test_ensembles_api 11 (pass, the only API files touching these paths); web PipelineStudio 45, columnBoard.helpers 60, ColumnBoard 33, history 11, linkedDataset 1, AlgorithmsStep 24 pass; tsc, eslint, ruff clean; `vite build` ok (5m36s). Not done: the stricter `likelyDateColumns` rule (dtype-based) from the review's "better" option.

Re-review 1: _rerank_finished_run checks without a lock first, then locks (key_share) only when something needs ranking, re-reads and re-checks under the lock, rolls back/commits on every exit. Tests: no lock when nothing to rank, anomaly late success. test_run_ranking 17, test_ensembles_api 11, ruff clean. "?" help buttons stay disabled in read-only panels (fieldset), not done.
