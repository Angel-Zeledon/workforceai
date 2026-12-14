# Task 33 review: text features done properly

Diff `review-1b550e48..d71e8ec8.diff` (branch `feat/studio-v2-t33`), read in two passes: the code hunks in full, then `uv.lock` skimmed for changed or removed packages. Read-only review. No tests re-run. Checks I ran are listed under "Checks run".

### Spec Compliance
- ❌ Issues found:
  - **Extra (forbidden by the controller ruling):** commit `d71e8ec8` edits `docs/revamp/DECISIONS.md` (diff L203-226: a new ADR) and `docs/revamp/release_notes_pycaret4.md` (diff L231-247). Implementers must not touch `docs/revamp/*`. The ADR and release-note text are also in the report, which is where they belong. The controller drops this commit at merge (Important #1).
  - Everything else in the brief is met:
    - **Rename (gap analysis §6.4, "rename the step to `svd_text_features`"):** `text.py` L605-637.
    - **Backward compatibility for the old id:**
      - Engine: `STEP_ALIASES` and `get_step`, `base.py` L478-482 and L566-575.
      - API: canonicalization at the API boundary, `schemas.py` L1054-1107.
    - **Real sentence-embedding step behind an optional `text` extra:** small CPU default model, download cache, a clear error when the extra is missing, real-model tests that skip without the extra, and web catalogue labels and parameter help that come from the API.
- ⚠️ Cannot verify from diff:
  - **The real sentence-transformers path has never run (report concern 3).** The lock resolves `sentence-transformers 6.3.0`, `transformers 5.22.2` and `torch 2.15`. These are newer than anything the code was written or tested against, and every test uses a `_FakeModel` that copies the code's own assumptions:
    - the `encode(..., batch_size, normalize_embeddings, convert_to_numpy, show_progress_bar)` keyword arguments
    - the `get_sentence_embedding_dimension()` method
    - the `SentenceTransformer(name, device=, cache_folder=)` constructor

    These match the documented 3.x API. Whether 6.x still matches is unverified.
  - **The lock will conflict with Task 32's lock (torch from the `deep-torch` extra).** The two torch requirements are not reconciled. The lock must be regenerated after both are merged.

### Strengths
- **The alias design is sound and complete for this branch.** One engine map, resolved in `get_step`. `register_step` refuses an id that is reserved as an alias. The catalogue never lists an alias. API models canonicalize steps on both input and output.
  - I checked every reader of step `type` in this tree (see "Checks run").
  - Engine compiler and validation (`simulate_schema` and `compile_pipeline_spec` both go through `get_step`): resolved.
  - Run snapshots (`dispatch.py:112` → `orchestrator.py:162-168` → `compile_pipeline_spec`): resolved.
  - Spec and template responses, which feed `catalogById.get(step.type)` in `PipelineStudio.tsx`, `PipelineStudioCanvas.tsx` and `RecommendationsPanel.tsx`: resolved.
  - Clone, template-from-spec and create-from-template copy the raw `steps_json`, but the copy is canonicalized when it is served and resolved when it runs.
  - Untouched, and none of them emit `embeddings`: the recommender (`steps/recommender.py`), the use-case templates (`use_case_templates.py`), and code export (no code path compiles step types).
  - There is no LLM pipeline-suggestion validator in this tree.
  - Old pickles hold sklearn objects (TfidfVectorizer + TruncatedSVD), not the step class, so they still load.
- **Fit and transform semantics are right.**
  - Frozen model: `fit` only loads it and records the width, so nothing leaks from training data.
  - Output names are deterministic, `<col>_emb_<i>`, through `_TextColumnAdapter.get_feature_names_out(input_features)`.
  - The model is kept off the estimator, so pickles carry no weights. A test pickles, clears the cache, unpickles and transforms.
  - The module imports only numpy, pandas and sklearn. A deployed pickle therefore unpickles without the extra, and `transform` fails with `MissingStepExtraError`, which names the install command.
- **Availability is checked cheaply.** `find_spec` is used without importing torch.
  - The test fixture gives the fake module a real `ModuleSpec`, so the real `find_spec` path is exercised.
  - `simulate_schema` turns a missing extra into a `StepValidationError`, so the validate endpoint returns valid=false with the install hint (API test L1188-1204).
  - `MissingStepExtraError` subclasses `ModuleNotFoundError`, so existing `except ImportError` handlers still catch it.
- **The web change is small and tolerant of older servers.**
  - A missing `available` field is treated as available.
  - An unavailable step stays listed, but Add and drag are disabled.
  - The badge uses a lucide icon and has light and dark variants.
  - Two tests cover it: one for the unavailable step, one for cards without the field.
- **The lock adds only packages, with one exception: `click`.** No existing package version changes other than click.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
1. **`docs/revamp/DECISIONS.md`, `docs/revamp/release_notes_pycaret4.md` (commit `d71e8ec8`, diff L203-247): edits a controller-forbidden path.**
   - The controller ruling says implementers do not edit `docs/revamp/*`.
   - The same text is in the report, so nothing is lost.
   - **Fix:** drop `d71e8ec8` at merge (the controller already plans this).

2. **`.github/workflows/test.yml:72, 132, 189, 300` together with `packages/engine/pyproject.toml` (diff L729-736) and `uv.lock`: every CI job now installs torch, CUDA wheels and sentence-transformers, and runs the real-model test.**
   - Four CI jobs run `uv sync --all-packages --all-extras`, and `--all-extras` now includes `text`. The pyproject comment says the extra is "deliberately NOT part of `full`", but that does not keep it out of `--all-extras`.
   - On the Linux runners, the lock resolves `torch 2.15` with about 15 `nvidia-*` CUDA 13 wheels, several GB in total (diff lock L757-835, L2574-2735). No CPU index is configured.
   - With the extra installed, `HAS_TEXT_EXTRA` becomes true, so `test_real_default_model_embeds_on_cpu` runs in CI and downloads the model from the Hugging Face Hub. That adds a network dependency and makes the job flaky.
   - The same applies to every developer following the documented `uv sync --all-packages --all-extras` setup (CLAUDE.md, global constraints).
   - **Why it matters:** CI time and disk grow sharply (GitHub runners have about 14 GB free), there is a real risk of running out of disk, and CI now depends on the HF Hub.
   - **Fix, either of:**
     - (a) In the workflows, sync with `--all-extras --no-extra text` and give the real-model tests an opt-in marker or environment flag.
     - (b) Pin torch to the CPU index through `[[tool.uv.index]]` (pytorch-cpu, `explicit = true`) plus `[tool.uv.sources] torch = { index = "pytorch-cpu" }`, so the lock never pulls CUDA wheels. Coordinate this with Task 32, which also adds torch.

3. **`packages/engine/pycaret/steps/_sentence_embeddings.py` L357-382 and L431-444: a fitted pipeline does not pin the model it was fitted with.**
   - `fit` records only `n_features_out_`.
   - At predict time on another host (a deployment or worker), `load_sentence_model(model_name)` fetches whatever the Hub's default branch holds at that moment. No `revision` is recorded or passed.
   - `transform` never checks that the encoded width still equals `n_features_out_`.
   - **Why it matters:** an immutable deployed artifact (AGENTS.md rule 3) can silently produce different features, or a different column count, if the upstream repo is updated. Serving also needs network access to the Hub on first predict: an offline or air-gapped deployment fails at request time, not at deploy time.
   - **Fix:**
     - Add an optional `revision` parameter, passed to `SentenceTransformer(..., revision=)`.
     - At fit, record the resolved commit (or at least the configured `revision`) as a fitted attribute and reuse it on reload.
     - Assert the width in `transform` (raise if `emb.shape[1] != n_features_out_`).
     - Document that a deployment host needs either the extra plus network access, or a pre-populated `PYCARET_TEXT_MODEL_CACHE`.

#### Minor (Nice to Have)
1. **`_sentence_embeddings.py` L436: `get_sentence_embedding_dimension()` is called without a guard.** If the resolved sentence-transformers 6.x renamed or removed this method, `fit` raises `AttributeError` before the probe fallback can run.
   - **Fix:** `getattr(model, "get_sentence_embedding_dimension", lambda: None)()`.
   - Run the two skipped tests once on a machine that has the extra (report concern 3).
2. **`_sentence_embeddings.py` L391-394: `_as_texts` treats only `None` and float NaN as missing.** `pd.NA` (pandas `string` dtype) becomes the literal text `"<NA>"` and is embedded as a word.
   - **Fix:** `"" if pd.isna(v) else str(v)` (guarded for non-scalars).
3. **`_sentence_embeddings.py` L442-456: every `transform` re-encodes the full input.**
   - `compare_models` with k-fold CV across about 15 models re-encodes the same texts hundreds of times on CPU.
   - Serving encodes twice per request, because `serving.py:79` calls `predict` and then `predict_proba`.
   - Not a correctness bug, but it makes the step slow in the Studio's main flow. Consider memoizing embeddings by text hash within a process (bounded LRU), or note the cost in the parameter help.
4. **`text.py` L683-690: `model_name` is a free-form string that any workspace member can set.** On the worker it loads any Hub repo or local path, and can download multi-GB repos into the server's cache (disk-fill). Remote code stays off (`trust_remote_code` defaults to False), so the risk is limited to disk and bandwidth.
   - **Fix:** consider an admin allowlist or size guard, or at least document it.
5. **`_sentence_embeddings.py` L375-381: the global `_MODEL_CACHE_LOCK` is held during the network download.** Every other model load in the process waits behind a first-time download.
   - **Fix:** use a per-key lock, or load outside the lock and use `setdefault`.
6. **Report accuracy (concern 1): the report says typer forces the click bump. It is actually `huggingface-hub 2.4.0`.**
   - The cached wheel metadata declares `click>=8.4.2,<9.0.0`.
   - `typer 0.29.1` no longer depends on click.
   - The bump is forced by uv's universal resolution across extras. To avoid it, cap `huggingface-hub` below 2.4 or accept it.
   - In the base lock, the only consumer of click is uvicorn (no upper bound), and the server CLI uses argparse. Impact checked: none found.
7. **`compiler.py` L31 / L103-117: for a legacy row, the validate endpoint's opaque placeholder column becomes `<embeddings:s1>`.** The endpoint reads the raw `steps_json`, so this placeholder differs from `<svd_text_features:s1>`. Cosmetic.
8. **`StepCatalogPanel.tsx` L94-98: when `requires_extra` is null but `available` is false, the copy reads "Needs optional extra" and `pip install 'pycaret[optional]'`.** That install command is wrong. The case is unreachable today, but either drop the hint or fall back to plain "Unavailable on this server".

### Checks run
- Grep for `"embeddings"` / `'embeddings'` across the worktree, excluding node_modules: only the alias map, docstrings, tests and an old plan doc. No hardcoded readers.
- Grep for readers of step type (`["type"]`, `.get("type")`, `get_step(`, `simulate_schema`, `compile_pipeline_spec`, `pipeline_spec_steps`, `steps_json`) in the engine and server, and for `catalogById.get(` / `.type ===` in the web. All paths resolve through `get_step` or receive canonicalized API responses. The recommender and use-case templates emit no text steps.
- Read `pipeline_specs.py` (create-time validation, validate, execute, clone, update) and `serving.py` (predict path, unpickle) to judge the alias and missing-extra behaviour at predict time.
- uv cache metadata: `huggingface-hub 2.4.0` requires `click>=8.4.2,<9.0.0`, `typer 0.29.1` has no click dependency, and `transformers 5.22.2` requires `huggingface-hub>=1.31.0,<3.0` and `typer`.
- `.venv/Scripts/python.exe -m uvicorn --help` with click 8.5.1 installed: exit 0, the CLI works.
- `.github/workflows/test.yml` and `infra/docker/Dockerfile.api`:
  - CI uses `--all-extras` in four places.
  - Docker uses `--extra prod` only, so the image is unaffected.

### Assessment
**Task quality:** Needs fixes
**Reasoning:** The rename, the alias, the missing-extra handling and the web badge are correct and well tested. Three things need fixing first. `--all-extras` CI and dev installs now pull CUDA torch and run a Hub-downloading test. Fitted pipelines are not pinned to a model revision or width, so a deployed artifact can drift. The forbidden `docs/revamp` commit has to be dropped.
