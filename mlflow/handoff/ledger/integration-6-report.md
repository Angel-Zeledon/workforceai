# Integration 6 report: T32 (deep-learning MLPs) + T33 (text features) into feat/studio-v2

Worktree `.worktrees/studio-v2`, base `c51957b8`. Nothing pushed, main untouched, no `version =` edits.

## Commits (on feat/studio-v2)

| SHA | Message |
|---|---|
| `e9351079` | feat(engine): deep-learning MLP estimators (T32) |
| `6e578e14` | feat(engine): text features and sentence embeddings (T33). Also holds the integration fixes: combined CI exclusions, `text` extra markers, the single relock, and the click constraint. |
| `e6ebdd4c` | docs: dev sync without the heavy ML extras; ADRs and release notes (T32, T33) |

## Merge strategy

I used `git merge --squash` for each branch, giving one commit per task.
- **T32.** Its history carries merge commit `8c9814ad` with a stale `uv.lock` and the WIP base `669aab2c`. A squash keeps both out of the branch history. The squash applied cleanly onto `c51957b8`.
- **T33.** The squash conflicted in three files, resolved as follows:
  - `.github/workflows/test.yml`: all 4 syncs combined into `--no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text`, with one merged comment.
  - `packages/engine/pyproject.toml`: both extra blocks kept.
  - `uv.lock`: took T32's side, then regenerated.
- **T33's forbidden docs edit** (`d71e8ec8`) and its revert (`c7e81130`) cancel out in the squash, so neither is in the tree.
- **Branch content landed intact.** Every other file each branch touched is byte-identical to its tip. `types.ts` and `schemas.py` differ from the T33 tip only by base-branch changes; T33's hunks are identical.

## Integration changes beyond the two branches

1. **`text` extra platform markers.** Both `sentence-transformers` and `torch` in `text` now carry the same torch-wheel marker as `deep-torch`. This follows the ruling that optional extras must never fail an install. T33 had `torch>=2.2` unmarked, so `--all-extras` would fail on macOS Intel. Where the marker is false, the step reports unavailable through its `find_spec` probe.
2. **Pinning click back.** The first `uv lock` (no `--upgrade`) moved click from 8.3.3 to 8.5.1 on almost every platform. The cause is `huggingface-hub` 2.4, which requires `click>=8.4.2`.
   - I added a lock-only `[tool.uv] constraint-dependencies = ["click<8.4"]` to the root `pyproject.toml`. It has no effect on published metadata.
   - With it, the lock resolves `huggingface-hub` 1.16.1 and `transformers` 5.17.0, where it previously had 2.4.0 and 5.22.2.
   - This is documented in the comment and in the T33 ADR. Drop the cap when click is bumped on purpose.

## Lock diff vs c51957b8

`uv lock --check` is clean (240 packages).
- **Removed:** none.
- **Version-changed:** none.
- **Added (35):**
  - torch side: torch 2.15.0 / 2.15.0+cpu (both from `download.pytorch.org/whl/cpu`), skorch, sympy, mpmath, networkx, fsspec;
  - keras side: keras 3.15.1, scikeras 0.13.0, tensorflow / tensorflow-cpu 2.21.0, plus TensorFlow's dependencies (absl-py, astunparse, gast, google-pasta, h5py, libclang, opt-einsum, optree, namex, rich, markdown-it-py, mdurl, termcolor, wheel, wrapt);
  - text side: sentence-transformers 6.3.0, transformers 5.17.0, huggingface-hub 1.16.1, hf-xet, tokenizers, safetensors, regex, typer, shellingham, tabulate.
- **No CUDA packages.** There are no `nvidia-*`, `cuda-*` or `triton` packages.
- **Resolution markers** went from 20 to 25, because of the platform forks from the new markers.

## Docs updated

The dev sync command is now `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text`. Updated:
- `CLAUDE.md`
- `CONTRIBUTING.md`
- `README.md`
- `docs/for_developers/SETUP.md`
- `docs/for_developers/TESTING.md`: table plus a paragraph on the opt-in env flags
- `packages/engine/README.md`
- the sdd `global-constraints.md` (untracked file)

`AGENTS.md` has no sync command.

Left as they were:
- `docs/revamp/PLATFORM_QUICKSTART.md`: append-only rule.
- `services/api/README.md`: `--package pycaret-server --all-extras` only selects server extras.
- Historical plans and reports.

`docs/revamp` changes are append-only (0 removed lines):
- **`DECISIONS.md`:** two new ADRs at the top. The T32 ADR comes from its report, plus an addendum covering the platform/Python markers, Keras being unavailable where TensorFlow has no wheel, the CPU-only torch index, and the weight_decay semantics note. The T33 ADR comes from its report, updated for the final design: torch listed directly with markers, the allowlist, revision pinning, and the click lock note. The container comments' reference to the "Neural-network estimators behind optional extras" ADR now resolves.
- **`release_notes_pycaret4.md`:** new bullets under "Session 2026-11-11 — Studio v2": 3 Added, 2 Changed/Build, 2 Tests, and a new Dependencies subsection with 2 DEPS bullets.

## Tests (single files, `-p no:cacheprovider`)

The venv was synced with the new command. A dry run first confirmed it only reinstalls `pycaret` and installs no torch.

| Command | Result |
|---|---|
| `pytest packages/engine/tests/test_deep_estimators.py` | 74 passed, 8 skipped (opt-in real-framework tests) |
| `pytest test_steps_sentence_embeddings.py test_steps_text.py` | 36 passed, 2 skipped (opt-in real-model tests) |
| `pytest test_catalogue.py test_param_help.py` (catalogue listing T32 touched) | 28 passed |
| `pytest test_describe_steps.py test_steps_registry.py test_pipeline_compiler.py` | 17 passed |
| `uv run --package pycaret-server pytest test_pipeline_steps_catalog.py test_pipeline_specs_api.py` | 15 passed |
| `uv run --package pycaret-server pytest test_api.py` | 21 passed |
| web `npx tsc -b --noEmit` | clean |
| web `vitest run StepCatalogPanel.test.tsx PipelineStudio.linkedDataset.test.tsx` | 11 passed |
| `ruff check` on the new deep / text engine files and tests | clean |

## Concerns

- **No real-framework test has run on the integrated branch.** Two opt-in runs are still owed on a machine with the extras:
  - `PYCARET_RUN_DEEP_TESTS=1` with `--extra deep`;
  - `PYCARET_RUN_TEXT_MODEL_TESTS=1` with `--extra text`.
  - The text one now runs against older `huggingface-hub` 1.16 / `transformers` 5.17 than T33 developed against. The API it uses, `HfApi().model_info().sha` and `SentenceTransformer(..., revision=)`, exists in both, but this is unverified.
  - The T32 opt-in Keras callback-identity assertion is still unverified.
- **The click cap is a judgment call.** The alternative was accepting click 8.5.1; its only base consumer is uvicorn. Removing the constraint and running `uv lock` restores hf-hub 2.4.
- **`--all-extras` failures from other packages remain.** Plain `--all-extras` still fails on macOS Intel and Python 3.15 because of `onnxruntime` and `psycopg-binary`, which predate this work (T32 report).
- **`docs/revamp/PLATFORM_QUICKSTART.md` still shows plain `--all-extras`**, because of the append-only rule.
- **Parked from reviews:**
  - `pycaret.deep.export` is not wired to any route;
  - `create_model(fold=int)` AttributeError;
  - the sentence-embedding transform re-encodes on every call (no cache);
  - a failed Hub lookup silently leaves the revision unpinned;
  - `PYCARET_TEXT_MODEL_ALLOWLIST` must be set on both the API and the workers.
