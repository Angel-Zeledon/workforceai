"""Build-time check: the image can train everything the product offers.

Run by ``infra/docker/Dockerfile.api``. The engine treats these libraries as
optional and silently drops the models that need a missing one, so an image
without them looks healthy while forecasting and anomaly detection do not work.
"""

from __future__ import annotations

import importlib
import sys

from pycaret.api import list_models

LIBRARIES = (
    "xgboost",
    "lightgbm",
    "catboost",
    "shap",
    "optuna",
    "pyod",
    "sktime",
    "statsmodels",
    "pmdarima",
    "onnx",
    "onnxruntime",
    "PIL",
    "skl2onnx",
    "nbformat",
    "openpyxl",
    "pyarrow",
)
MIN_MODELS = {
    "classification": 18,
    "regression": 25,
    "clustering": 8,
    "anomaly": 8,
    "time_series": 10,
}
BOOSTERS = {"xgboost", "lightgbm", "catboost"}


def main() -> int:
    problems: list[str] = []
    for name in LIBRARIES:
        try:
            importlib.import_module(name)
        except Exception as exc:  # noqa: BLE001 - a broken native wheel counts too
            problems.append(f"{name}: {type(exc).__name__}: {exc}")
    for task, minimum in MIN_MODELS.items():
        ids = {m.id for m in list_models(task)}
        print(f"{task}: {len(ids)} models")
        if len(ids) < minimum:
            problems.append(f"{task}: only {len(ids)} models, expected at least {minimum}")
        if task in {"classification", "regression"} and not ids >= BOOSTERS:
            problems.append(f"{task}: missing {sorted(BOOSTERS - ids)}")
    for problem in problems:
        print("MISSING", problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
