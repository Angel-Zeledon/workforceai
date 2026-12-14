"""Display names for the report: algorithms, pipeline steps, origins and measures.

The step names are the ones the web Columns step shows (``studio.json`` ``ops``),
the algorithm names the catalogue's. The report never prints an internal id.
"""

from __future__ import annotations

from typing import Any

STEPS: dict[str, dict[str, str]] = {
    "es": {
        "imputation": "Rellenar valores que faltan",
        "standard_scaler": "Estandarizar",
        "minmax_scaler": "Escalar de 0 a 1",
        "robust_scaler": "Escalar sin extremos",
        "maxabs_scaler": "Escalar por el máximo",
        "normalizer": "Escalar cada fila",
        "quantile_transformer": "Repartir valores por igual",
        "power_transformer": "Dar forma de campana",
        "log_transform": "Logaritmo",
        "one_hot_encoding": "One-hot (una columna por categoría)",
        "ordinal_encoding": "Numerar las categorías",
        "label_encoding": "Codificar etiquetas",
        "frequency_encoding": "Qué tan común es",
        "target_encoding": "Resultado medio por categoría",
        "target_encoding_plus": "Resultado medio seguro por categoría",
        "lag_features": "Valores pasados",
        "stability_selection": "Selección estable de columnas",
        "binary_encoding": "Código binario",
        "date_extraction": "Separar la fecha en partes",
        "cyclical_encoding": "Tratar como ciclo",
        "winsorization": "Limitar los extremos",
        "outlier_treatment": "Recortar valores atípicos",
        "drop_columns": "Quitar columnas",
        "rename_columns": "Cambiar nombre",
        "change_dtype": "Cambiar tipo",
        "tfidf": "Importancia de palabras",
        "bag_of_words": "Contar palabras",
        "svd_text_features": "Temas del texto",
        "sentence_embeddings": "Significado del texto",
        "pca": "Combinar columnas",
        "low_variance_removal": "Quitar columnas que casi no cambian",
        "correlation_removal": "Quitar información repetida",
        "feature_selection": "Conservar las columnas más útiles",
    },
    "en": {
        "imputation": "Fill missing values",
        "standard_scaler": "Standardise",
        "minmax_scaler": "Scale from 0 to 1",
        "robust_scaler": "Scale ignoring extremes",
        "maxabs_scaler": "Scale by the maximum",
        "normalizer": "Scale each row",
        "quantile_transformer": "Spread values evenly",
        "power_transformer": "Make it bell-shaped",
        "log_transform": "Logarithm",
        "one_hot_encoding": "One-hot (one column per category)",
        "ordinal_encoding": "Number the categories",
        "label_encoding": "Label encoding",
        "frequency_encoding": "How common it is",
        "target_encoding": "Average result per category",
        "target_encoding_plus": "Safe average result per category",
        "lag_features": "Past values",
        "stability_selection": "Stable column selection",
        "binary_encoding": "Binary code",
        "date_extraction": "Split into date parts",
        "cyclical_encoding": "Treat as a cycle",
        "winsorization": "Cap the extremes",
        "outlier_treatment": "Clip outliers",
        "drop_columns": "Remove columns",
        "rename_columns": "Rename",
        "change_dtype": "Change type",
        "tfidf": "Word importance",
        "bag_of_words": "Word counts",
        "svd_text_features": "Text topics",
        "sentence_embeddings": "Text meaning",
        "pca": "Combine columns",
        "low_variance_removal": "Remove columns that hardly change",
        "correlation_removal": "Remove repeated information",
        "feature_selection": "Keep the most useful columns",
    },
}

#: Algorithms the product highlights, in the words of the web app.
ALGORITHMS: dict[str, dict[str, str]] = {
    "es": {
        "lr": "Regresión logística / lineal",
        "rf": "Random forest",
        "gbc": "Gradient boosting",
        "gbr": "Gradient boosting",
        "kmeans": "K-means",
        "hclust": "Agrupamiento jerárquico",
        "iforest": "Isolation forest",
        "knn": "K vecinos más cercanos",
        "pca": "PCA",
        "naive": "Ingenuo (naive)",
        "snaive": "Ingenuo estacional",
        "ets": "Suavizado exponencial (ETS)",
        "theta": "Theta",
        "dummy": "Referencia simple (ignora los datos)",
    },
    "en": {
        "lr": "Logistic / linear regression",
        "rf": "Random forest",
        "gbc": "Gradient boosting",
        "gbr": "Gradient boosting",
        "kmeans": "K-means",
        "hclust": "Hierarchical clustering",
        "iforest": "Isolation forest",
        "knn": "K-nearest neighbours",
        "pca": "PCA",
        "naive": "Naive",
        "snaive": "Seasonal naive",
        "ets": "Exponential smoothing (ETS)",
        "theta": "Theta",
        "dummy": "Simple baseline (ignores the data)",
    },
}
# Task-specific refinements where the same id means different things.
_TASK_ALGORITHMS: dict[tuple[str, str, str], str] = {
    ("es", "classification", "lr"): "Regresión logística",
    ("es", "regression", "lr"): "Regresión lineal",
    ("en", "classification", "lr"): "Logistic regression",
    ("en", "regression", "lr"): "Linear regression",
}
SYNTHETIC = {
    "es": {
        "stacked": "Modelos apilados",
        "blended": "Mezcla de modelos",
        "ensembled": "Conjunto de modelos",
    },
    "en": {"stacked": "Stacked models", "blended": "Blend of models", "ensembled": "Model ensemble"},
}


def _catalogue_name(task: str, model_id: str) -> str | None:
    try:
        from pycaret.api.catalogue import model_containers
        from pycaret.core.tasks import TaskType

        container = model_containers(TaskType(task)).get(model_id)
        name = getattr(container, "name", None)
        return str(name) if name else None
    except Exception:  # noqa: BLE001 - the catalogue is a nicety, never a requirement
        return None


def algorithm_name(task: str, model_id: str, lang: str) -> str | None:
    """The catalogue name of ``model_id`` (``None`` when it has no readable one)."""
    if (lang, task, model_id) in _TASK_ALGORITHMS:
        return _TASK_ALGORITHMS[(lang, task, model_id)]
    if model_id in SYNTHETIC[lang]:
        return SYNTHETIC[lang][model_id]
    if task in ("time_series", "anomaly", "clustering") and model_id in ALGORITHMS[lang]:
        return ALGORITHMS[lang][model_id]
    return _catalogue_name(task, model_id) or ALGORITHMS[lang].get(model_id)


def step_name(step_type: str, lang: str) -> str | None:
    return STEPS[lang].get(step_type)


def looks_internal(text: Any) -> bool:
    """True for ids such as ``time_series`` or a bare lower-case code."""
    s = str(text or "").strip()
    return bool(s) and (" " not in s) and (s == s.lower()) and (s.isalnum() or "_" in s)
