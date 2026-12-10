# task-edfollow review (independent, read-only, no tests run) - 1b69e4e0 vs feat/studio-v2 (e882bf73)

### Verdict: CHANGES (4 small must-fix)

### Must fix
1. **Re-ranking a finished run is not stable and not limited to "a trial was added"** - services/api/pycaret_server/runs/orchestrator.py `_rerank_finished_run` (called from every `reconcile_run_status` on a succeeded run, also after a failed / cancelled late trial: ensembles.py:717-723, api/runs.py:214,235).
   - `select(Trial).where(run_id)` has no ORDER BY, and `rank_order` breaks ties / NaN by input order (anomaly has no metric at all, so input order IS the rank). On Postgres the row order changes after the first stamping UPDATE, so tied models (several at Accuracy 1.0) can swap `is_best`: the run-level promote (api/deployments.py:248, `is_best`) then takes another model than the one shown before.
   - A run finished before ranked_by was recorded gets re-ranked by the new rule even when the late ensemble FAILED or was cancelled, although ranking.py `run_ranked_by` promises "their stored ranks are kept as they are".
   Fix: (a) return unless some succeeded, non-baseline trial with metrics has `rank is None`; (b) order trials by existing rank (nulls last), created_at, id, so ties and anomaly keep their place and new ones go last. Test: a tie keeps the old best; a failed late trial changes nothing; anomaly keeps its best.
2. **Late tuned trials are not ranked** - `RunOrchestrator._insert_followon_trial` (orchestrator.py ~700-752; the tune / bagging action of api/runs.py:1541,1598) inserts the trial as `succeeded` and never calls `reconcile_run_status`; only the blend / stack job does. The report says tuned works; the test calls reconcile by hand. Fix: reconcile `source_run_id` after the commit (guarded like ensembles.py), with a test through that method.
3. **Swapping a switched-off step deletes columns from later, active steps** - columnBoard.helpers.ts `replaceOperation`: `consumes(op.type)` does not look at `replacement.enabled` (replaceStep does). Chip of an OFF fill -> change to One-hot: later scalers lose that column although the one-hot does not run; the notice only says "replaced". Fix: `replacement.enabled && ...`, test.
4. **Viewer read-only has two open doors** - ColumnOpPanel.tsx has no `disabled` (ColumnBoard chips still open it: operation, settings, Remove, earlier / later, turn on) and AlgorithmsStep does not pass `disabled` to AlgorithmCard. A viewer ends with "Unsaved changes" they can never save, and every link asks to leave. Pass `disabled` to both (this also closes pipeux follow-up 11, edits lost during a save).

### Should fix (same round if cheap)
- **The auto date column is not the server's rule.** Client: profile kind `datetime` (engine `infer_kind`: 90% parse, "." counts as separator) over the profile sample. Server (`date_column_from_schema` -> `datetime_like_columns`): real datetime dtype, or every non-null value has a digit and one of the date punctuation marks and all parse. A text column like "01.02.2024", or with a few bad dates, is blocked here but is an ordinary feature for the server: existing steps show a false problem and cannot be edited, and because it also leaves `availableColumns` (PipelineStudio.tsx:290) Check answers "column missing" for a pipeline that trains. Minimum: filter `availableColumns` by `explicitDate` only (the validate / preview endpoints find the date column themselves). Better: in `likelyDateColumns`, accept kind `datetime` directly only when `dtype` starts with "datetime", else also require digit + punctuation in the samples. With 0 or 2+ candidates behaviour is as before.
- "background chip across versions" test: the `.catch(() => null)` makes the prompt optional; assert it.
- `_rerank_finished_run` has no row lock: two late trials finishing together are fine (the last one sees both terminal, writes are the same), but a trial inserted already `succeeded` between read and commit could leave two `is_best`. `select(Run).with_for_update()` closes it.

### Checked
- (a) The changed test is an artefact: navigation is stubbed there, so the page stays on the saved-over path with edits. In the app the move after Save / Check / Train goes through `guard.bypass` (synchronous), the Back redirect too; stage / step changes keep the same path; the training chip and results link go to another page and ask only when something is really unsaved. No legitimate in-app move prompts. Version picker onto a saved-over version now asks (wanted).
- (b) Registered / deployed / promoted models keep their own Pipeline row (stored_path, sha256), nothing is rewritten; retraining decides on trial metrics itself (retraining.py `_decide`), not on rank; run events, emails, auto-publish and retrain finalisation are not fired again (early return). Baseline is never ranked. `_finish_trial_if_active` + expire_all means the new metrics are read. Non-succeeded runs are untouched. A late ensemble that beats the rest becoming what run-level promote picks is the intent.
- (c) readOnly only when the access answer says can_edit false; loading / error leaves the editor usable (API refuses). Superuser and workspace admins are owner in `effective_role`, same role check as the PATCH: editors are not locked out.
- Follow-ups 1 (one swap per text column), 2 (apart from must-fix 3), 3 (PCA components), 10 (missing column can be unticked), POP-only staysOn, `wanted` resync, problem buttons, SDK field, removal of custom_metrics (no reader left in services/api): done. en/es keys match. No merge conflict with feat/studio-v2.
- Pending gates: PipelineStudio.linkedDataset, vite build, test files of ensembles / runs on the final head (not run by the implementer).

---

## Re-review 1 - 61838b81 (API), 8707f62a (web), by reading, nothing run

### Verdict: CHANGES (1 must-fix, introduced by the new lock; everything else fixed)

### Must fix
1. **The new run row lock can stay held through explainability** - orchestrator.py:1518. `FOR UPDATE` is taken before the three early returns (trials in flight, nothing unranked, empty leaderboard), none of which commits. `execute_trial_job` (:1396-1407) calls `reconcile_run_status` and then computes `_safe_explain` in the same transaction before its commit. Scenario on Postgres: the last two trials of a run finish together on two workers; worker A finalises, worker B finds the run succeeded, locks the row, returns early and explains for seconds to minutes. Meanwhile anything inserting a row that points at that run (events, jobs incl. auto-publish, trials / ensembles, comments: FK checks take KEY SHARE, which FOR UPDATE blocks) or updating / deleting the run waits. The test DB is SQLite, where the lock is a no-op, so the tests cannot see it.
   Fix: do the cheap checks first and take the lock only when there is something to rank, then re-read the trials (`populate_existing`) and re-check under it; end every return after the lock with `session.rollback()` (or commit). Use `with_for_update(key_share=True)` (FOR NO KEY UPDATE) so inserts that reference the run are never blocked.

### Fixed
- 1 Re-rank: only with a succeeded, ranked-able trial that has no rank; order by rank (nulls last), created_at, id, so ties, anomaly and legacy runs keep their best. Tests for tie, failed late trial and legacy run are real. (The anomaly test adds a FAILED trial, so it covers the "nothing to rank" return, not a succeeded late one; the ordering covers that by reading.)
- 2 `_insert_followon_trial` reconciles the source run after its commit; the test goes through the real method.
- 3 `replacement.enabled &&`, tested.
- 4 ColumnOpPanel and AlgorithmCard are fieldset-disabled; Done and "open step" stay usable; tested. Cosmetic: the "?" help buttons inside those fieldsets and the card's fold button are off for viewers too.
- Should-fix: `availableColumns` leaves out only the explicit date column, so Check / preview follow the server; the test asserts the prompt. The stricter `likelyDateColumns` stays open (can follow): a few odd text-date columns are still locked on the board.
