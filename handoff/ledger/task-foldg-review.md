# Review: task FOLDG (feat/studio-v2-foldg, 53c10899 / 96c1a6e1 / 620412a0)

### Spec Compliance
- ✅ Spec compliant. fold_groups + groupkfold/stratifiedgroupkfold, group-aware split, per-call groups=, TS rejection, API validation + pass-through, web selector with tooltips are all present.
- ⚠️ Cannot verify from diff / not run: web rendering at 375px and light/dark (no browser check; classes are responsive flex-wrap with dark: variants, looks fine by reading). Per-call `groups` on TS verbs needs sktime (untested, as reported).

### Checks run
- Engine `tests/test_fold_groups.py`: 37 passed (3m34). API `test_fold_groups_api.py` + `test_ensembles_validation.py`: 46 passed. Web `AlgorithmsStep.validation.test.tsx`: 10 passed.
- Probe: setup with a duplicate row index + group column -> `ValueError: Found input variables with inconsistent numbers of samples` (see Important/Minor below).

### Strengths
- GroupBoundSplitter looks groups up by row index, not position, so inner folds, train-only, and train+holdout (finalize) all stay aligned; outlier removal / any row subset keeps alignment because labels are keyed by the original index. Missing-label and missing-index rows raise instead of silently misaligning.
- Group column is dropped from X before split/preprocessing/custom_preprocessing, so it can't leak into features; orchestrator removes it from the step schema.
- Every verb funnels through `_resolve_cv`; compare now resolves once (bad fold/groups no longer swallowed by errors="ignore"). Tests use a recording GroupKFold asserting groups arrive and zero leaks per verb (compare/create/tune/ensemble/blend/stack/calibrate).
- Validation is layered: engine ConfigurationError, API 422 (target, step use, dataset/frame column, TS, strategy/group pairing), UI blocks Train on mismatch.
- API tests do assert real behaviour (snapshot and every trial job carry fold_groups; 422 paths), so they would fail without the code (rule checks return 200/accept otherwise; merge into setup_overrides is asserted on the snapshot). Judged by reading; I did not mutate the tree to prove red.

### Issues
#### Critical (Must Fix)
None.

#### Important (Should Fix)
None strictly blocking. Closest: duplicate row index (below) is non-silent (it crashes), so kept Minor.

#### Minor (Nice to Have)
1. experiment.py `GroupBoundSplitter.groups_for` / `_extract_fold_groups`: a data frame with a non-unique index makes `groups.loc[index]` return extra rows -> cryptic "inconsistent numbers of samples" at create_model. Fail early in `_extract_fold_groups` (`if not data.index.is_unique: raise ConfigurationError(...)`) or reset the index internally. API-loaded data is normally a RangeIndex, so low exposure.
2. experiment.py `_group_train_test_split`: the holdout is no longer stratified and train_size counts groups (documented). With few/imbalanced groups the holdout may have one class; only the train single-class case is checked. Consider also warning/raising on a single-class holdout.
3. `calibrate_model(cv=<int>)` behaviour change (now seeded, shuffled, via _resolve_cv) affects non-group users too; release note mentions it, fine, but worth a regression test on non-group numbers.
4. Web: a stored `fold_groups` that is later used by a step or becomes the target is not blocked in the UI (only the API 422 at train/execute catches it). `ValidationSettings` keeps it visible so it can be cleared; acceptable, could add a candidate-check to `validationProblem`.
5. Plan-param `groups` forwarded to ensembles is not exercised end to end (author concern 4); per-call `groups` on stack + finalize raises a clear error (concern 5). Acceptable but undocumented in the UI.
6. API tests were written after the code (author admitted); coverage is good, so no action beyond awareness.

### Assessment
**Task quality:** Approved (with minors)
**Reasoning:** Group alignment is keyed by index and consistently applied across every CV verb and finalize, the group column never reaches features, and validation exists at engine, API and UI layers; all touched tests pass. Only edge cases (duplicate index, unstratified holdout, 375px/dark unverified) remain.
