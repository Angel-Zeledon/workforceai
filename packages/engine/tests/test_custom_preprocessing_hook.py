from __future__ import annotations

import pandas as pd
import pytest
from sklearn.preprocessing import StandardScaler


def test_custom_preprocessing_used_instead_of_flags():
    from pycaret.tasks import ClassificationExperiment

    df = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "y": [0, 1, 0, 1, 0, 1, 0, 1],
        }
    )
    custom = StandardScaler()
    exp = ClassificationExperiment(
        target="y", session_id=0, n_jobs=1, fold=2, custom_preprocessing=custom
    )
    exp.fit(df)
    assert exp._fit_state["preprocess_pipeline"] is not None


def test_custom_preprocessing_conflicts_with_normalize_flag():
    from pycaret.core.errors import ConfigurationError
    from pycaret.tasks import ClassificationExperiment

    df = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "y": [0, 1, 0, 1]})
    exp = ClassificationExperiment(
        target="y",
        session_id=0,
        n_jobs=1,
        fold=2,
        normalize=True,
        custom_preprocessing=StandardScaler(),
    )
    with pytest.raises(ConfigurationError):
        exp.fit(df)
