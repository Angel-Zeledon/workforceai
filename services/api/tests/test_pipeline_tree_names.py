"""The pipeline diagram tree names columns instead of positions."""

from __future__ import annotations

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler

from pycaret_server.api.runs import _serialise_estimator


def test_remainder_branch_uses_column_names() -> None:
    df = pd.DataFrame({"id": [1, 2, 3], "age": [3.0, 4.0, 6.0], "plan": [1, 0, 1]})
    ct = ColumnTransformer(
        [("scale", StandardScaler(), ["age"]), ("gone", "drop", ["id"])],
        remainder="passthrough",
    ).fit(df)
    tree = _serialise_estimator("root", ct)
    by_name = {b["name"]: b for b in tree["branches"]}
    assert by_name["remainder"]["remainder"] is True
    assert by_name["remainder"]["columns"] == ["plan"]
    assert by_name["gone"]["remainder"] is False
    assert by_name["gone"]["transformer"]["class"] == "drop"
    assert by_name["scale"]["columns"] == ["age"]


def test_positions_kept_when_names_unknown() -> None:
    import numpy as np

    ct = ColumnTransformer([("s", StandardScaler(), [0])], remainder="passthrough").fit(
        np.array([[1.0, 2.0], [2.0, 3.0], [3.0, 5.0]])
    )
    tree = _serialise_estimator("root", ct)
    assert {b["name"]: b["columns"] for b in tree["branches"]}["remainder"] == [1]
