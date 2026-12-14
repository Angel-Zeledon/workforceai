"""Measure the unsupervised use cases' documented score ranges.

Supervised and forecasting cases are measured by training them through the API
(``pytest -m slow services/api/tests/test_use_case_cases.py``). The unsupervised
ones have no trial metric, so this script reproduces the check on the case's own
sample, where the generator knows which rows it planted:

- clustering: silhouette of k-means / hierarchical clustering with 4 groups;
- anomaly: share of the planted anomalies among the 5% highest-scoring rows.

Run from the repo root: ``python scripts/measure_use_cases.py``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pycaret.steps.compiler import compile_pipeline_spec
from pycaret_server import use_case_data
from pycaret_server.use_case_templates import get_template
from pyod.models.iforest import IForest
from pyod.models.knn import KNN
from pyod.models.pca import PCA as PyodPCA
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.metrics import silhouette_score


def _features(template_id: str) -> tuple[np.ndarray, np.ndarray | None]:
    t = get_template(template_id)
    frame, truth = use_case_data.generate(t.sample_dataset)
    pipe = compile_pipeline_spec(t.steps_list(), initial_columns=list(frame.columns))
    return np.asarray(pipe.fit_transform(frame), dtype=float), truth


def main() -> None:
    x, _ = _features("customer-segmentation")
    for name, model in (
        ("kmeans", KMeans(4, n_init=10, random_state=0)),
        ("hclust", AgglomerativeClustering(4)),
    ):
        print(
            f"segmentation {name} silhouette", round(silhouette_score(x, model.fit_predict(x)), 3)
        )
    x, truth = _features("transaction-anomaly")
    assert truth is not None
    top = int(round(0.05 * len(x)))
    for name, model in (
        ("iforest", IForest(random_state=0)),
        ("knn", KNN()),
        ("pca", PyodPCA(random_state=0)),
    ):
        scores = model.fit(x).decision_scores_
        flagged = np.argsort(scores)[::-1][:top]
        caught = truth[flagged].sum() / truth.sum()
        print(f"anomaly {name} planted caught in top 5%", round(float(caught), 3))
    print(pd.Series({"rows": len(x), "planted": int(truth.sum())}).to_string())


if __name__ == "__main__":
    main()
