## Task 17: Tuning choice per algorithm

**Do:** In each algorithm card (Task 5) add "Tuning: None / Random search /
Grid search" with "Iterations" (random) and CV folds. Backend: add
`search_algorithm` ("random" | "grid") to the supervised tune path
(`packages/engine/pycaret/core/supervised.py`, mirroring `time_series.py`'s
grid dispatch), and let a trial run `tune` after `create` when its model's
entry has tuning set (per-model `tuning` in `model_selection.models[]`,
validated like params). Manual params are the fixed part; the catalogue's
search space (`tune_grid` / `tune_distributions`) is the searched part.
Tests at engine, API and web level.
**Depends on:** Tasks 2, 5.

---

