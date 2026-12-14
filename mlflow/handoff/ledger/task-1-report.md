# Task 1 report

Merged feat/model-catalogue-and-hyperparams (no conflicts, merge commit 83a947c8; its message lacks the trailers). Added `family` to ModelCard (default "Other"), `model_family()` in catalogue.py (module-path rules, task fallback for anomaly/time series). to_dict serialises it, so both server routes return it; server route code needed no change (describe route already returns hyperparameters). ruff --fix applied UP033 (lru_cache -> functools.cache) in catalogue.py.

Tests: test_catalogue.py 8 passed (5 tasks, rf, lr, unknown). Server `-k describe` 5 passed (incl. new family/hyperparameter tests, 404).
test_models.py::test_model_equality_clustering fails with joblib BrokenProcessPool (loky un-serialize) - environmental on Windows, trains models, unrelated to catalogue; not verified on base.
ruff check/format clean on touched files.

Files: packages/engine/pycaret/api/{cards,catalogue}.py, packages/engine/tests/test_catalogue.py, services/api/tests/test_api.py, docs/revamp/release_notes_pycaret4.md.
Concerns: release-notes heading uses `## Session 2026-11-11 — Studio v2` per brief (existing blocks use `# Session — date —`). Optional libs: family tests do not depend on them.
