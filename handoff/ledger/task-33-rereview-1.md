# Task 33 re-review 1 (fix round 1)

Scope: `review-d71e8ec8..88366839.diff`, read in full (the lock is excluded from that diff and was checked with git, below), plus the "## Fix round 1" notes. Commits reviewed: `c7e81130`, `8f73c04c`, `88366839`. Read-only review. No tests re-run.

### Spec Compliance
- ✅ Spec compliant.
  - The forbidden docs edit is reverted. `git diff --stat 1b550e48..88366839 -- docs/revamp` is empty, so `docs/revamp` is net-unchanged against the base.
  - The ADR and release-note text now live only in the report.
- ⚠️ Cannot verify from diff: the real `sentence-transformers` 6.3.0, `transformers` 5.22.2 and `huggingface-hub` 2.4.0 calls are still unexercised:
  - `SentenceTransformer(..., revision=)`
  - the `encode(...)` keyword arguments
  - `HfApi().model_info(name, revision=).sha`

  The opt-in real-model test now asserts that `revision_` is truthy, so it will catch a silent pinning failure when someone runs it. Someone must run it once: `PYCARET_RUN_TEXT_MODEL_TESTS=1` on a machine with the extra.

### Verification of the round-0 findings

**Important #1 (docs/revamp edit): fixed.** `c7e81130` reverts `d71e8ec8` exactly (diff L121-166). The net change against `1b550e48` is empty.

**Important #2 (CI and dev installs pull CUDA torch and run a Hub test): fixed.**
- All four `--all-extras` syncs in `test.yml` (L75, L135, L192, L303) add `--no-extra text`. No other `--all-extras` use exists in `.github/`, `infra/` or `scripts/`.
- Root `pyproject.toml` L25-36 pins `torch = { index = "pytorch-cpu" }` and adds an explicit `[[tool.uv.index]]` block. Lines 21-37 are byte-identical to `sv2-t32/pyproject.toml` (checked with `diff`).
- The `text` extra lists `torch>=2.2` directly, so the source pin applies to it.
- Lock: `git diff d71e8ec8..88366839 --stat -- uv.lock` reports 118 insertions and 300 deletions.
  - Zero `nvidia-*`, `cuda-*` or `triton` entries remain.
  - torch resolves to `2.15.0+cpu` (and `2.15.0` on macOS), both from `download.pytorch.org/whl/cpu`.
  - Across `1b550e48..88366839`, the only changed version of a pre-existing package is still `click` 8.3.3 → 8.5.1. Every other version line is a new package.
- The real-model tests need the extra and `PYCARET_RUN_TEXT_MODEL_TESTS=1` (test L655-659).

**Important #3 (no model pin, no width check): fixed.**
- `fit` resolves and stores `revision_` (`_sentence_embeddings.py` L435-441).
- Every `transform` loads `revision_` (L451), and the in-process cache key includes the revision (L313).
- `transform` raises a clear `ValueError` on a width mismatch (L452-458).
- The step description and the module docstring document the serving requirement: Hub access, or a pre-filled `PYCARET_TEXT_MODEL_CACHE` plus `HF_HUB_OFFLINE=1`.
- I checked the pinning failure modes:
  - **Hub reachable:** pins the commit sha. With `revision=<sha>`, a copied cache resolves from `snapshots/<sha>` offline.
  - **Local path:** `Path(model_name).exists()` keeps the configured revision and never calls the Hub. This matches how sentence-transformers itself decides between a local path and a Hub id.
  - **Offline or `HF_HUB_OFFLINE=1`, private or gated repo, any Hub error:** falls back to the configured revision, possibly `None`, which means no pin (Minor 1).
  - **Pickles from before this change:** `getattr(self, "revision_", None)` keeps them loadable. None exist outside this branch anyway.

**Minors from round 0:**
- (1) `get_sentence_embedding_dimension` is now looked up with `getattr`, with a probe fallback (L437-440). Tested by `_NoDimModel`.
- (2) `pd.NA`, `NaT` and NaN are detected by a scalar-guarded `pd.isna` (L357-371). Tested.
- (3) CV and serving re-encoding: not changed. Acknowledged as a follow-up; still Minor.
- (4) Model allowlist: done. Details under "Parameter-validation hook".
- (5) Per-model lock (L282-328): cache hits take no lock, and a first-time load blocks only the same key. Tested.
- (6) Report corrected: huggingface-hub, not typer, forces the click bump.
- (7) The opaque placeholder uses the canonical id (`compiler.py` L505). Tested.
- (8) The web no longer invents a pip command: "Unavailable" and "Unavailable on this server." (`StepCatalogPanel.tsx` L92-108). Tested.

### Parameter-validation hook (`validate_params`) and the allowlist
- **Where the hook runs:** `simulate_schema` (`compiler.py` L513-515), after the availability check and before any column check. That gives this coverage:
  - **API spec create with a dataset:** `create_spec_family` → `_validate_spec_columns(check_steps=True)` → `simulate_schema`, so a disallowed model returns 422.
  - **API validate endpoint:** reports the error as valid=false.
  - **Run execution:** the worker's `_build_experiment` → `compile_pipeline_spec` → `simulate_schema`, so the run fails with a `StepValidationError` before `build`.
  - **Defence in depth:** `build()` (text.py L596-598) and `fit()` (L431-433) re-check, so a disallowed model is never downloaded by any path.
  - **Not covered (pre-existing):** `PATCH /pipeline-specs/{id}` and create-without-dataset never call `simulate_schema` for any step. So a disallowed model can be saved and is only caught at validate or run time (Minor 3).
- **`*` in the allowlist:** any entry equal to `*` (alone or mixed, e.g. `a/b,*`) returns `None`. Every model is then accepted, and `model_name` becomes a free `string` param. Otherwise the param is an `enum` whose choices are the allowlist. Tested (L741-750).

### Strengths
- The pinning logic is small and readable, falls back safely, and is covered with a fake Hub module (sha, offline and local-path cases) plus a pickle round-trip that reloads the pinned commit.
- The allowlist is enforced at three layers (validation, build, fit), and the catalogue shows the allowed models as a dropdown.
- The lock change is clean: CPU torch only, no CUDA, and no collateral version changes beyond the already-justified click bump.
- The `[tool.uv]` block is byte-identical to Task 32's, so that part of the two branches merges cleanly.

### Issues

#### Critical (Must Fix)
None.

#### Important (Should Fix)
None.

#### Minor (Nice to Have)
1. **`_sentence_embeddings.py` L338-346: a failed Hub lookup silently produces an unpinned artifact.**
   - `except Exception: return revision` means an offline fit, or a changed `huggingface_hub` API, gives `revision_ = None` with no signal.
   - `model_info` is called without a timeout, so a black-holed network can stall `fit`.
   - **Fix:** log a warning when the pin falls back to `None`, and pass `timeout=10` to `model_info`.
2. **The allowlist is read from the environment of each process.** The API process (catalogue, validate) and the workers (runs) must both set `PYCARET_TEXT_MODEL_ALLOWLIST`, or validation and runs disagree. Worth one line in the module docstring or the deployment docs.
3. **Pre-existing gap, not a regression: `PATCH /pipeline-specs/{id}` and create-without-dataset skip `simulate_schema`.** So a disallowed model, like any other invalid step, is accepted at save time and caught at validate or run time.
4. **Root `pyproject.toml` L25-30 (copied from Task 32 on purpose): the comment refers to `--extra deep` and a `deep-torch` comment.** Neither exists on this branch until Task 32 merges. This is harmless, and keeping the bytes identical is intentional.
5. **Carried over: every `transform` re-encodes its input** (CV folds, and predict plus predict_proba on serving). Acknowledged in the report as a follow-up.

### Checks run
- `git log --oneline -5`: the three fix commits are on top of `d71e8ec8`.
- `git diff --stat 1b550e48..88366839 -- docs/revamp`: empty.
- `git diff d71e8ec8..88366839 --stat -- uv.lock`: 118 insertions, 300 deletions.
- In `88366839:uv.lock`:
  - `grep -cE 'name = "(nvidia-|cuda-|triton)'` returns 0.
  - The torch entries are `2.15.0` and `2.15.0+cpu`, both from the CPU index.
  - The only `-version` line in the `1b550e48..88366839` lock diff is click 8.3.3.
- `grep -rn all-extras .github infra scripts`: all four occurrences carry `--no-extra text`.
- `diff` of root `pyproject.toml` lines 21-37 against `sv2-t32`: identical.
- Read `pipeline_specs.py` (`check_steps`, `create_spec_family`, the update and validate routes) and `orchestrator.py` L155-175 to place the `validate_params` hook on the create, validate and run paths.

### Assessment
**Task quality:** Approved
**Reasoning:** All three Important findings are fixed and verified: docs are net-unchanged, there is no CUDA torch and no forced Hub test in CI, and the model revision and width are pinned. The new allowlist hook runs on spec creation (when a dataset is linked), on validate, on run execution, and inside build and fit. What remains is Minor polish, plus the one-time opt-in real-model test that still has to be run.

**Verdict: Approved.** Must-fix list: none. Recommended before final merge: run `PYCARET_RUN_TEXT_MODEL_TESTS=1 uv run pytest packages/engine/tests/test_steps_sentence_embeddings.py -q` once on a machine with the `text` extra, and regenerate `uv.lock` after Task 32 merges.
