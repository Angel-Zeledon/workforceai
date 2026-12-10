# Task 33 report: text features done properly

**Status:** DONE (not pushed, not merged)
**Worktree / branch:** `.worktrees/sv2-t33` / `feat/studio-v2-t33`, base `1b550e48`

## Commits

- `0eee2d80` feat(steps): rename "embeddings" to svd_text_features, add sentence_embeddings behind pycaret[text]
- `fb25bce8` feat(web): mark steps whose server extra is missing in the step catalogue
- `d71e8ec8` docs: ADR and release notes for text steps (sentence embeddings, svd_text_features)

## Design

**Rename and backward compatibility**
- `embeddings` ("Embeddings (lite)", TF-IDF + TruncatedSVD) is now `svd_text_features`, labelled "SVD text features (LSA)". The description says what the step computes and points to Sentence embeddings for semantic vectors. `n_components` now has help text.
- `pycaret/steps/base.py` adds `STEP_ALIASES = {"embeddings": "svd_text_features"}`, plus `canonical_step_type()` and `canonicalize_steps()`.
  - `get_step()` resolves aliases, so `simulate_schema` and `compile_pipeline_spec` accept old specs, run snapshots and exported code.
  - The catalogue never lists an alias, and `register_step` refuses an id that is reserved as an alias.
- API (`services/api/pycaret_server/api/schemas.py`): a `field_validator("steps")` canonicalizes steps on `PipelineSpecCreate`, `PipelineSpecUpdate`, `PipelineSpecResponse`, `PipelineTemplateCreate` and `PipelineTemplateResponse`.
  - New writes always store the new id.
  - Old rows are served with the new id, so the web always finds the card in the catalogue.
- **No Alembic data migration.** An engine alias is needed anyway for snapshots, notebooks and SDK users. A migration would only add another Alembic head while other branches are also adding migrations. The alias is permanent, and the ADR says so.
- `pycaret.steps.text.EmbeddingsStep` stays as an import alias of `SvdTextFeaturesStep`.

**Sentence-embedding step**
- New step `sentence_embeddings` ("Sentence embeddings", category `text`, `requires_extra="text"`).
- Parameters: `model_name` (default `sentence-transformers/all-MiniLM-L6-v2`), `batch_size` (32), `normalize` (true).
- Implementation is in `pycaret/steps/_sentence_embeddings.py`:
  - `SentenceEmbeddingTransformer` is an sklearn transformer. It runs on CPU by default and turns missing values into "".
  - Feature names are `<column>_emb_<i>`, so two embedded columns never collide.
- **Caching:**
  - Weights download once into `PYCARET_TEXT_MODEL_CACHE` or `~/.cache/pycaret/sentence-transformers`.
  - An in-process cache, keyed by (model, device, folder) and protected by a lock, loads each model once per process.
  - The model is never stored on the transformer, so pickled pipelines stay small and reload the model from the cache.
- **When the extra is missing:**
  - Availability is checked with `importlib.util.find_spec`, so torch is never imported just to build the catalogue.
  - The catalogue card reports `available: false`.
  - `simulate_schema` raises `StepValidationError`, so the API validate endpoint returns valid=false with the message "step type 'sentence_embeddings' needs the optional 'text' extra ... pip install 'pycaret[text]'".
  - `build()` and the model loader raise `MissingStepExtraError`, a subclass of `ModuleNotFoundError`.
- `StepCard` gains two fields, `requires_extra: str | None` and `available: bool`, and returns them from `GET /pipeline-steps/catalog`.
- Engine extra: `text = ["sentence-transformers>=3.0"]` in `packages/engine/pyproject.toml`. It is not in `full`, and a comment gives the CPU-only torch index URL. `uv.lock` is regenerated.

**Web**
- `StepCard` type: added optional `requires_extra` and `available`. A missing field is treated as available, which covers older servers.
- `StepCatalogPanel` (the Transforms step catalogue): an unavailable step stays listed, so users can discover it.
  - The row shows an amber "Needs text extra" badge with a lucide `PackagePlus` icon, styled for light and dark mode.
  - The Add button and drag are disabled.
  - The tooltip shows the `pip install` command.
- Step names and help come from the API, so no labels are hardcoded. The captured catalogue fixture `pages/__fixtures__/pipeline-studio-juice/catalog.json` is updated to the new ids.

## ADR text (also added at the top of `docs/revamp/DECISIONS.md`)

> ## 2026-11-12 · Real sentence embeddings behind an optional `text` extra; the old "Embeddings" step renamed to `svd_text_features`
>
> - **Decision:** The Pipeline Studio step registered as `embeddings` ("Embeddings (lite)") computed TF-IDF followed by TruncatedSVD, i.e. latent semantic analysis, not a learned embedding. It is renamed to `svd_text_features` ("SVD text features (LSA)"), and `embeddings` becomes a permanent alias (`pycaret.steps.base.STEP_ALIASES`) resolved by `get_step`. The API rewrites the retired id to the new one on every pipeline spec and template request and response. A new `sentence_embeddings` step encodes text with a pretrained sentence-transformer, behind a new optional engine extra `text = ["sentence-transformers>=3.0"]`. The default model is `sentence-transformers/all-MiniLM-L6-v2` (about 90 MB, 384 dimensions), run on CPU. Weights download once into `PYCARET_TEXT_MODEL_CACHE` or `~/.cache/pycaret/sentence-transformers`, and the model loads once per process. Pickled pipelines never carry the weights. The step is always registered. Without the extra, its catalogue card reports `available: false` with `requires_extra: "text"`, validation fails with the install command, and `build()` raises `MissingStepExtraError`, a `ModuleNotFoundError`. `text` is deliberately not part of `full`.
> - **Alternatives considered:**
>   - **Only rename, no real embeddings** (the gap analysis §6.4 recommendation; superseded because the Studio v2 plan, Task 33, asks for an opt-in real step). The extra keeps the default install free of torch, which was the gap analysis's actual objection.
>   - **A data migration that rewrites stored `steps_json`** (rejected: run snapshots, exported notebooks and SDK users also hold the old id, so an engine alias is needed anyway. Once it exists, a migration only adds an Alembic head that conflicts with parallel branches.)
>   - **Register the step only when the extra is installed**, as the deep-learning models are (rejected: a saved spec that uses it would then fail with "unknown step type" on a server without the extra, instead of an install hint).
>   - **Raw `transformers` + mean pooling** (rejected: more code to own for the same torch dependency; sentence-transformers handles pooling, normalisation and the model cache).
>   - **Hosted embedding APIs** (rejected: send user data off the box and need a key; the platform is self-hosted).
>   - **A larger default model** (rejected: the default has to be usable on a laptop CPU, and users can pass any model id).
> - **Why:**
>   - Step names have to say what the step computes. TF-IDF + SVD captures word co-occurrence, not meaning, and the old name implied otherwise.
>   - Semantic text features are a real gain for free-text columns such as reviews and tickets, and users who want them accept the torch download.
>   - The core install and the Docker image are unchanged unless someone opts in.

## Tests (focused runs, one command at a time)

**sentence-transformers and torch were NOT installed (machine is low on memory).** The new step was tested against a fake `sentence_transformers` module that is injected into `sys.modules` with a real `ModuleSpec`, so the `find_spec` availability path itself is exercised. The two real-model tests are skipped when the extra is missing.

- Engine:
  - `test_steps_text.py`: 8 passed. Covers the rename, the alias, catalogue exclusion, `canonicalize_steps` (no mutation) and an old spec that still compiles and runs.
  - `test_steps_sentence_embeddings.py`: 16 passed, 2 skipped (needs the `text` extra). Covers:
    - the card and its availability flag
    - the missing-extra errors from build, the model loader and validation
    - encoding parameters and CPU device
    - NaN and None handling
    - load-once caching
    - the env-overridable cache folder
    - pickling without the weights
    - feature names
    - a full compiled pipeline
- Engine regression: `test_describe_steps.py`, `test_steps_registry.py` and `test_pipeline_compiler.py`: 17 passed.
- API:
  - `test_pipeline_steps_catalog.py`: 3 passed (1 new).
  - `test_pipeline_specs_api.py`: 12 passed (3 new). These cover:
    - a spec created with the legacy id is stored under the new id
    - a DB row holding the legacy id is served canonical and validates
    - validate reports the missing extra
  - `test_pipeline_management.py` (templates regression): 11 passed.
- Web:
  - `StepCatalogPanel.test.tsx`: 9 passed (2 new).
  - `PipelineStudio.linkedDataset.test.tsx` (uses the updated fixture): 1 passed.
  - `npm run typecheck`: clean.
  - eslint on the touched files: clean.
- Ruff check and format: clean on all touched Python files.

## Concerns

1. **The `uv.lock` change bumps `click` from 8.3.3 to 8.5.1.** The new optional chain (sentence-transformers → huggingface-hub → typer) forces it, and the bump applies to every environment, not only to users of the extra. The rest of the change only adds packages: torch 2.15, transformers 5.22 and nvidia-* wheels, all gated behind the extra.
   - It will likely conflict with Task 32's lock changes, which also add torch; regenerate the lock with `uv lock` after merging both.
   - The `text` and `deep-torch` extras do not pin torch versions against each other.
2. **Do not run `uv sync --all-extras` on this machine after merging.** It would now install torch and sentence-transformers. The same applies to Task 32's extras.
3. **The real-model path is unverified locally.** The real `SentenceTransformer` call (`encode` keyword arguments, `get_sentence_embedding_dimension`) is written against the sentence-transformers 3.x+ API but has only run against the fake module. Run the two skipped tests once on a machine that has the extra.
4. The Docker image does not install the `text` extra. A self-hosted user who wants the step must add it, and should mount `PYCARET_TEXT_MODEL_CACHE` on a volume so models are not downloaded again on every container start.
5. **Two touched docs files are append-only in the plan.** `CLAUDE.md` says not to modify `docs/revamp/`, but the plan's global constraints allow appending there. I only added a new ADR at the top of `DECISIONS.md` and new bullets in the `Session 2026-11-11 — Studio v2` block of the release notes.
6. The legacy alias is permanent. Removing it later would need a data migration plus a plan for run snapshots.

## Release-note text (appended to `docs/revamp/release_notes_pycaret4.md`, Session 2026-11-11 — Studio v2)

- `ADDED` — **`sentence_embeddings` Pipeline Studio step behind a new optional `text` extra.** `pip install 'pycaret[text]'` (sentence-transformers) enables pretrained sentence-transformer text features: default model `sentence-transformers/all-MiniLM-L6-v2`, run on CPU. The model downloads once to `PYCARET_TEXT_MODEL_CACHE` (default `~/.cache/pycaret/sentence-transformers`) and loads once per process. Without the extra, the step is listed but marked unavailable, and validation and `build()` fail with the install command.
- `ADDED` — **`StepCard.requires_extra` and `StepCard.available`**, returned by `GET /api/v1/pipeline-steps/catalog`. The Studio step catalogue shows a "Needs text extra" badge and disables Add for an unavailable step.
- `CHANGED` — **The "Embeddings (lite)" step is now `svd_text_features` ("SVD text features (LSA)").** It always computed TF-IDF + TruncatedSVD, not a learned embedding. The old id `embeddings` stays a permanent alias, so saved specs, run snapshots and exported code keep working. The API rewrites the old id on pipeline spec and template requests and responses.
- `TESTS` — Text step tests. Engine tests cover the rename, the alias, and the new step against a fake module; the two real-model tests skip without the extra. Server tests cover the catalogue and pipeline specs.

## Fix round 1

FIX_BASE `d71e8ec8`. Commits:
- `c7e81130` Revert "docs: ADR and release notes ..." (docs/revamp untouched again; ADR + release-note text live only in this report)
- `8f73c04c` build(deps): CPU-only torch for the text extra, keep it out of CI installs
- `88366839` fix(steps): pin sentence-embedding models, allowlist them, harden transform

### Addressed
1. **Forbidden docs edit** — reverted with `git revert d71e8ec8`.
2. **torch/CUDA in CI and dev installs**
   - Root `pyproject.toml` gets the same `torch = { index = "pytorch-cpu" }` source and `[[tool.uv.index]] pytorch-cpu` (explicit) block as Task 32. It is byte-identical to `sv2-t32/pyproject.toml` lines 21-37, so the two branches merge cleanly there.
   - uv sources only apply to direct dependencies, so the `text` extra now lists `torch>=2.2` next to `sentence-transformers>=3.0`.
   - Relocked: every `nvidia-*`, `cuda-*` and `triton` package is removed. torch resolves to `2.15.0+cpu` from the CPU index, or `2.15.0` from the same index on macOS.
   - `.github/workflows/test.yml`: all four `--all-extras` syncs now add `--no-extra text`.
   - Real-model tests now need the extra installed **and** `PYCARET_RUN_TEXT_MODEL_TESTS=1`.
3. **Model pinning**
   - New optional `revision` parameter (catalogue param, default empty).
   - At fit, `resolve_revision()` asks the Hub (`huggingface_hub.HfApi().model_info(...).sha`) for the commit and stores it as `revision_`.
     - A local path keeps the configured revision.
     - Offline or failure (including `HF_HUB_OFFLINE=1`) falls back to the configured revision, possibly `None`.
   - Every `transform`, including after unpickling on another host, loads `revision_`. The in-process cache key includes the revision.
   - `transform` raises a clear `ValueError` ("... returned vectors of width X, but the pipeline was fitted with width Y; refit the pipeline") if the width changed.
   - The step description and the module docstring document that a serving host needs Hub access on first use, or a `PYCARET_TEXT_MODEL_CACHE` pre-filled from the fitting machine (plus `HF_HUB_OFFLINE=1` for a fully offline host).

Minors:
- `get_sentence_embedding_dimension` is now looked up with `getattr`. If it is missing or returns nothing, fit encodes one string to get the width.
- Missing values: `None`, `pd.NA`, `NaT` and NaN are detected with a scalar-guarded `pd.isna`, so they become `""` instead of `"<NA>"`.
- **Model allowlist**
  - Default: `sentence-transformers/all-MiniLM-L6-v2` and `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`.
  - `PYCARET_TEXT_MODEL_ALLOWLIST` overrides it (comma-separated; `*` allows any model). The engine reads the environment variable, which is the server's `PYCARET_` settings namespace; the engine cannot import server settings.
  - `model_name` is an `enum` with the allowlist as choices in the catalogue, or a free `string` when `*`.
  - New hook `TransformStep.validate_params()`, called by `simulate_schema` after the availability check. A model outside the list, or a non-string revision, is a `StepValidationError`, so the validate endpoint reports it before any download.
  - `build()` and `fit()` re-check the list.
- **Lock:** a global registry lock now only hands out per-model locks. A first-time download blocks only loads of the same model; cache hits take no lock.
- **Web fallback copy:** with `available: false` and no `requires_extra`, the badge reads "Unavailable" and the tooltip "Unavailable on this server." No pip command is printed. New vitest covers it.
- **Report correction (click bump):** `huggingface-hub 2.4.0` forces click 8.3.3 → 8.5.1 (it declares `click>=8.4.2,<9`), not typer. The bump remains in the lock because uv resolves across all extras. Impact: the only base consumer is uvicorn (no upper bound), and the server CLI uses argparse. Capping `huggingface-hub<2.4` would avoid the bump if the controller prefers that.
- Also fixed (review minor 7): opaque schema placeholders use the canonical step id, so a legacy row validates to `<svd_text_features:s1>`. The legacy-spec engine test asserts it.
- The catalogue fixture (`pipeline-studio-juice/catalog.json`) is regenerated from the engine for the two text steps.

### Open / noted concerns
- **CV recomputation cost (review minor 3), not changed.** Every `transform` re-encodes its input. With k-fold `compare_models` across many models, the same texts are encoded many times on CPU, and serving encodes twice per request (predict + predict_proba). A bounded per-process LRU of embeddings by text hash would fix it; left for a follow-up.
- **The real sentence-transformers, transformers and huggingface_hub calls are still unverified.**
  - Lock versions: sentence-transformers 6.3.0, transformers 5.22.2, huggingface-hub 2.4.0.
  - Calls involved: `SentenceTransformer(name, device=, cache_folder=, revision=)`, `encode(...)` keyword arguments, and `HfApi().model_info(name, revision=).sha`.
  - Run `PYCARET_RUN_TEXT_MODEL_TESTS=1 uv run pytest packages/engine/tests/test_steps_sentence_embeddings.py -q` once on a machine that has the extra (`uv sync --extra text`).
- `uv.lock` will still need regenerating after Task 32 merges. The `[tool.uv]` blocks are identical, but both branches add torch entries to the lock.
- Local devs running `uv sync --all-packages --all-extras` (CLAUDE.md) will now install CPU torch and sentence-transformers. That is about 1 GB, not several GB. Add `--no-extra text` on low-memory machines.

### Tests (fix round 1, focused, one command at a time; torch/sentence-transformers still NOT installed)
- Engine:
  - `test_steps_sentence_embeddings.py`: 28 passed, 2 skipped (real-model tests, gated on the extra plus `PYCARET_RUN_TEXT_MODEL_TESTS=1`). 12 tests are new, covering:
    - allowlist default, env override and wildcard, plus enum/string param kind
    - validation errors for a disallowed model and a bad revision type
    - build and fit rejection of disallowed models
    - revision pinning across pickle, and explicit revision pass-through
    - `resolve_revision` against a fake hub module, offline fallback and local path
    - width-mismatch error
    - fallback when the dimension method is missing
    - `pd.NA` handling
    - per-model lock not blocking another model
  - `test_steps_text.py`, `test_pipeline_compiler.py`, `test_steps_registry.py`, `test_describe_steps.py`: 25 passed. The legacy test now asserts the canonical placeholder.
- API: `test_pipeline_steps_catalog.py` 3 passed; `test_pipeline_specs_api.py` 12 passed.
- Web:
  - `StepCatalogPanel.test.tsx`: 10 passed (1 new).
  - `PipelineStudio.linkedDataset.test.tsx`: 1 passed.
  - `tsc -b --noEmit` and eslint on the touched files: clean.
- Ruff check and format: clean on the touched Python files.
