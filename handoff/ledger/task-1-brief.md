## Task 1: Engine — land the model catalogue with hyperparameters and families

**Context.** Branch `feat/model-catalogue-and-hyperparams` (commit `b990c5ed`,
"wip: …") holds an unfinished but substantial
`packages/engine/pycaret/api/catalogue.py` plus a rewrite of
`packages/engine/pycaret/api/describe.py` that replaces hand-written
`ModelCard` literals with cards derived from
`get_all_model_containers()`. It was verified on 2026-11-11 that
`model_card(TaskType("classification"), "rf")` returns 15 `ParameterCard`s
(kinds bool/enum/int/float/unknown, defaults, min/max, descriptions, group
`"Search space"` or `"Other parameters"`).

**Do:**
1. `git merge --no-ff feat/model-catalogue-and-hyperparams` into
   `feat/studio-v2`; resolve anything; make it pass ruff.
2. Add `family: str` to `ModelCard` (`packages/engine/pycaret/api/cards.py`),
   derived deterministically in `catalogue.py` from the estimator class's
   module path (`class_def.__module__`), first match wins:
   - `"Trees & ensembles"`: module contains `sklearn.ensemble`, `sklearn.tree`,
     `xgboost`, `lightgbm`, `catboost`
   - `"Linear models"`: `sklearn.linear_model`, `sklearn.discriminant_analysis`
     (LDA/QDA)
   - `"Neighbors"`: `sklearn.neighbors`
   - `"Support vector machines"`: `sklearn.svm`
   - `"Naive Bayes"`: `sklearn.naive_bayes`
   - `"Neural networks"`: `sklearn.neural_network`
   - `"Clustering"`: `sklearn.cluster`, `kmodes`
   - `"Anomaly detection"`: `pyod`, or the model's task is anomaly
   - `"Forecasting"`: `sktime`, `statsmodels`, `prophet`, or task is time series
   - otherwise `"Other"`.
   Serialise it wherever `ModelCard` is serialised (check `to_dict`/asdict
   usage and the server's `describe` routes).
3. Server: `GET /api/v1/describe/models/{model_id}?task=…` already exists
   (`services/api/pycaret_server/api/describe.py:30`). Make sure it returns the
   card **with** `hyperparameters` and `family`, and that
   `GET /describe/models?task=…` returns `family` (hyperparameters may stay
   empty in the list for payload size).
4. Tests:
   - engine: catalogue non-empty for **all five** tasks
     (classification, regression, clustering, anomaly, time_series); `rf`
     classification card has `n_estimators` (kind int, default 100, min 10,
     max 300), `criterion` (enum containing `gini`, `entropy`), family
     `"Trees & ensembles"`; `lr` → `"Linear models"`; every card has a
     non-empty `family`.
   - server: describe-model route returns hyperparameters for `rf`; 404 for
     unknown model id.
5. Release-notes entry (ADDED) — create the `## Session 2026-11-11 — Studio v2`
   block.

**Files:** `packages/engine/pycaret/api/{catalogue,describe,cards}.py`,
engine test file (new `packages/engine/tests/test_catalogue.py`),
`services/api/pycaret_server/api/describe.py`, a server test file.

---

