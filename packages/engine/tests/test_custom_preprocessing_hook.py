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


def test_custom_preprocessing_bare_transformer_works_through_create_model():
    """A bare (non-Pipeline) sklearn transformer — the exact shape this
    constructor's docstring advertises — must survive past fit() into
    create_model(), not just be storable."""
    from pycaret.tasks import ClassificationExperiment

    df = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "y": [0, 1, 0, 1, 0, 1, 0, 1],
        }
    )
    exp = ClassificationExperiment(
        target="y",
        session_id=0,
        n_jobs=1,
        fold=2,
        custom_preprocessing=StandardScaler(),
    )
    exp.fit(df)
    result = exp.create_model("lr")
    assert result.pipeline is not None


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


# ------------------------------------------------------ unsupervised (Finding 1)


def test_clustering_custom_preprocessing_used_instead_of_flags():
    """Post-review fix: ClusteringExperiment must accept custom_preprocessing
    and route it through `_native_setup_unsupervised` the same way
    ClassificationExperiment routes it through `_native_setup_supervised`."""
    from pycaret.tasks import ClusteringExperiment

    df = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "z": [8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0],
        }
    )
    exp = ClusteringExperiment(session_id=0, n_jobs=1, custom_preprocessing=StandardScaler())
    exp.fit(df)
    assert exp._fit_state["preprocess_pipeline"] is not None


def test_clustering_custom_preprocessing_survives_through_create_model():
    from pycaret.tasks import ClusteringExperiment

    df = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "z": [8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0],
        }
    )
    exp = ClusteringExperiment(session_id=0, n_jobs=1, custom_preprocessing=StandardScaler())
    exp.fit(df)
    result = exp.create_model("kmeans", num_clusters=2)
    assert result.pipeline is not None


def test_clustering_custom_preprocessing_conflicts_with_normalize_flag():
    from pycaret.core.errors import ConfigurationError
    from pycaret.tasks import ClusteringExperiment

    df = pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "z": [4.0, 3.0, 2.0, 1.0]})
    exp = ClusteringExperiment(
        session_id=0,
        n_jobs=1,
        normalize=True,
        custom_preprocessing=StandardScaler(),
    )
    with pytest.raises(ConfigurationError):
        exp.fit(df)


def test_anomaly_custom_preprocessing_used_instead_of_flags():
    """AnomalyExperiment gets the same custom_preprocessing wiring as
    ClusteringExperiment — both route through `_native_setup_unsupervised`."""
    from pycaret.tasks import AnomalyExperiment

    df = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "z": [8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0],
        }
    )
    exp = AnomalyExperiment(session_id=0, n_jobs=1, custom_preprocessing=StandardScaler())
    exp.fit(df)
    assert exp._fit_state["preprocess_pipeline"] is not None
