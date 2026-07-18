"""Text-vectorization steps.

These steps operate on a single text column (as a 1-D input) rather
than a DataFrame slice, because sklearn's text vectorizers expect an
iterable of strings. The compiler (Task 10) special-cases ``category
== "text"`` steps to pass a squeezed Series instead of a DataFrame.
"""

from __future__ import annotations

from typing import Any

from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
from sklearn.pipeline import Pipeline as SkPipeline

from pycaret.api.cards import ParameterCard, ParameterKind
from pycaret.steps.base import TransformStep, register_step


@register_step
class TfidfStep(TransformStep):
    id = "tfidf"
    name = "TF-IDF"
    category = "text"
    description = "Term-frequency / inverse-document-frequency vectorization."
    applicable_dtypes = ["text"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(name="max_features", kind=ParameterKind.INT, default=200, minimum=1)
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> TfidfVectorizer:
        return TfidfVectorizer(max_features=int(params.get("max_features", 200)))


@register_step
class BagOfWordsStep(TransformStep):
    id = "bag_of_words"
    name = "Bag of Words"
    category = "text"
    description = "Raw term-count vectorization."
    applicable_dtypes = ["text"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(name="max_features", kind=ParameterKind.INT, default=200, minimum=1)
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> CountVectorizer:
        return CountVectorizer(max_features=int(params.get("max_features", 200)))


@register_step
class EmbeddingsStep(TransformStep):
    id = "embeddings"
    name = "Embeddings (lite)"
    category = "text"
    description = (
        "Dense text embedding via TF-IDF + TruncatedSVD (a lightweight, "
        "dependency-free approximation — not a transformer-based embedding)."
    )
    applicable_dtypes = ["text"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(name="n_components", kind=ParameterKind.INT, default=50, minimum=1)
        ]

    @classmethod
    def build(cls, params: dict[str, Any]) -> SkPipeline:
        n_components = int(params.get("n_components", 50))
        return SkPipeline(
            [
                ("tfidf", TfidfVectorizer(max_features=max(200, n_components * 4))),
                ("svd", TruncatedSVD(n_components=n_components, random_state=0)),
            ]
        )
