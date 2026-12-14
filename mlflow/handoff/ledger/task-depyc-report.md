# Task depyc: plan for removing the PyCaret name and dependency

Status: PLAN DONE, nothing renamed. Branch `feat/studio-v2-depyc` (worktree `.worktrees/sv2-depyc`, based on studio-v2 b7289060), commit **3a6b8efb**.
Plan: `docs/superpowers/specs/2026-11-22-depycaret-plan.md`.

## Facts
- **(a) PyPI dependency:** the build and runtime use none. All `pycaret*` entries in `uv.lock` are editable workspace members, Dockerfile.api runs `uv sync --frozen`, and there are no requirements files. Six places still reach upstream:
  - E1: export bundles and deploy kits pin `pycaret==4.0.0a8` (`exports/bundle.py:101-135`, via `packages_distributions()`). That installs **upstream PyPI pycaret 4.0.0a8** (FSL-licensed, uploaded 2026-05-08, and diverged from our engine).
  - E2: the colab notebook runs `pip install pycaret==4.0.0a3`.
  - E3: `release.yml` trusted-publishes to the PyPI project `pycaret`.
  - E4: `datasets.py:97` `get_data()` downloads from `raw.githubusercontent.com/pycaret/datasets`.
  - E5/E6: docs and upstream metadata (CODEOWNERS @moezali1, FUNDING, URLs).
  - `pycaret-server` and `pycaret-monitor` were never on PyPI (404). Every candidate name is free.
- **(b) Inventory:** 672 of 1,647 files, 7,798 lines, 14,881 occurrences, 348 paths to rename (215 `pycaret_server/`, 118 `engine/pycaret/`). By token:
  - `pycaret_server` 2,484 occurrences
  - engine imports 1,673
  - `PYCARET_*` 1,328 (138 names, 375 in tests)
  - `PyCaret` 828
  - `pycaret-server` 403
  - `pycaret[extra]` 96
  - `X-PyCaret-*` 84
  - monitor 40
  - `@pycaret/ui` 13

  The per-category table is in plan §0.2.
- **License:**
  - Code from before 99adbd64 (2026-04-27) is MIT (`Copyright (c) 2024 PyCaret`). 19 engine files carry MIT headers. All of this must be retained, and the plan adds a NOTICE file (needs owner approval).
  - The 17 upstream commits after that date (~51.5k lines) are **FSL-1.1-MIT with a Competing Use clause**, and renaming does not change that. This needs legal review before a commercial launch. The "mlflow" brand vs the MLflow trademark should go to the same review.
  - **Verified defect:** the engine wheel ships **no license file**. `license-files` points to `packages/engine/LICENSE`, which is missing.

## Decided names
- Engine: import `mles`, dist `mlflow-es-engine`.
- Server: import `mlflow_es_server`, dist and CLI `mlflow-es-server`, with the legacy `pycaret-server` entry point kept. No `mlflow-server` alias (it clashes with OSS MLflow).
- Monitor: becomes `mlflow_es.monitor`.
- Env: `MLFLOW_` canonical, `PYCARET_` still read.
- Headers: brand-neutral (`X-Monitor-Key`, `X-Webhook-*`), legacy accepted.
- Web package: `@mlflow-es/web`.
- Images: `mlflow-es-*`.
- Existing DB and role names are kept.

## Key design
- A permanent import alias (a MetaPathFinder at the front of `sys.meta_path`, plus a `.pth` in the engine wheel) maps `pycaret.*` and `pycaret_server.*` to the new packages so stored pickles keep loading. Artifacts are not rewritten, because their sha256 values are stored and artifacts are immutable.
- Legacy pickle fixtures are generated **before** the rename.
- The codemod uses stdlib regex plus `ast` checks, 18 ordered rules, path and line allowlists, and a residual report that must come back empty.

## Packages
16 implementation packages, 10 verification shards, and the prod rollout. The order is:
1. Phase 0 freeze. The 6 unmerged `feat/studio-v2-*` branches must land or park first.
2. Phase 1: 7 parallel compat packages under the old names.
3. WP2: one rename commit.
4. Phase 3: 7 parallel residual packages with disjoint file sets.

Owner input needed: WP1f (licensing) and WP1g (vendored engine wheel in bundles).

## Top risks
Plan §6 has the evidence for each:
1. FSL/MIT licensing.
2. Pickles reference `pycaret.*`.
3. A naive alias creates duplicate modules.
4. Bundles pin upstream PyPI pycaret.
5. Accepted header names come from parameter names (`x_pycaret_monitor_key`, `x_pycaret_key`).
6. Customer compose files call `pycaret-server`, and registry upgrades don't replace them.
7. Default volume, DB and SQLite names carry the name.
8. localStorage refresh token and Redis queue keys carry the name.
9. Webhook receivers verify `X-PyCaret-Signature`.
10. Merge conflicts: HEAD moved during this analysis.

Not done: nothing was executed or renamed, and prod was not touched. I ran one scratch wheel build to check what the wheel contains.
