# Task report: boosting extra
Branch feat/studio-v2-boost, commit 9dc11371 (base 5ac42579). Status: done.

- packages/engine/pyproject.toml: boosting = xgboost>=2.0, lightgbm>=4.0, catboost>=1.2; added to full. Markers: Linux x86_64/aarch64, Windows AMD64, macOS (xgboost also Windows ARM64, where lightgbm/catboost have no wheel). Wheels verified on PyPI; xgboost/lightgbm are py3-none, catboost has cp311-cp314.
- uv lock (no --upgrade): added catboost 1.2.10, lightgbm 4.7.0, xgboost 3.4.1 (and 3.2.0 for a second marker fork), graphviz 0.21, nvidia-nccl-cu12/cu13 2.32.6. No other packages changed; no pin needed.
- CI: test.yml already uses --all-extras with only deep/text excluded, so boosting is included; no edit.
- Docs: ADR at top of DECISIONS.md, line under Studio v2 / Added / Packaging in release notes, bullet in STUDIO_V2.md.
- Tests: the two target tests pass; gen_hyperparams_i18n.py --check: 0 untranslated; services/api test_pipeline_steps_catalog.py + test_api.py -k "catalog or describe or models": 10 passed.

## Follow-up: CPU-only XGBoost (commit f63f0ac0)
xgboost-cpu on Linux x86_64/aarch64 and Windows AMD64/ARM64; xgboost on macOS only. nvidia-nccl-cu12/cu13 removed from the lock. Two xgboost versions (3.2.0, 3.4.1) remain in the lock because the lock already forks per marker; not changed. import xgboost works with xgboost-cpu (3.4.1). Target tests pass (2), generator 0 untranslated. ADR updated.
