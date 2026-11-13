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
        return [ParameterCard(name="max_features", kind=ParameterKind.INT, default=200, minimum=1)]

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
        return [ParameterCard(name="max_features", kind=ParameterKind.INT, default=200, minimum=1)]

    @classmethod
    def build(cls, params: dict[str, Any]) -> CountVectorizer:
        return CountVectorizer(max_features=int(params.get("max_features", 200)))


@register_step
class SvdTextFeaturesStep(TransformStep):
    """TF-IDF followed by TruncatedSVD (latent semantic analysis).

    Registered as ``"embeddings"`` before Studio v2 Task 33. It never was a
    learned embedding, so it was renamed; ``"embeddings"`` stays a permanent
    alias (``pycaret.steps.base.STEP_ALIASES``) for saved pipeline specs.
    """

    id = "svd_text_features"
    name = "SVD text features (LSA)"
    category = "text"
    description = (
        "Dense text features from TF-IDF compressed with TruncatedSVD (latent "
        "semantic analysis). Fast and dependency-free; captures word "
        "co-occurrence, not meaning. For semantic vectors use Sentence embeddings."
    )
    applicable_dtypes = ["text"]
    changes_columns = True

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        return [
            ParameterCard(
                name="n_components",
                kind=ParameterKind.INT,
                default=50,
                minimum=1,
                description="Number of SVD components (output columns) to keep.",
            )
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


#: Backward-compatible import name for the class formerly registered as
#: ``"embeddings"``.
EmbeddingsStep = SvdTextFeaturesStep


@register_step
class SentenceEmbeddingsStep(TransformStep):
    """Pretrained sentence-transformer embeddings, behind ``pycaret[text]``.

    Always registered so saved specs keep resolving; when the extra is
    missing the catalogue card says ``available=False``, validation fails
    with an install hint, and ``build`` raises ``MissingStepExtraError``.
    """

    id = "sentence_embeddings"
    name = "Sentence embeddings"
    category = "text"
    description = (
        "Semantic vectors from a pretrained sentence-transformer model, run on "
        "CPU. The model is downloaded once, cached, and pinned to the exact "
        "revision used at fit. Servers that predict with it need Hub access or "
        "a pre-filled PYCARET_TEXT_MODEL_CACHE (offline use). Requires the "
        "optional 'text' extra: pip install 'pycaret[text]'."
    )
    applicable_dtypes = ["text"]
    changes_columns = True
    requires_extra = "text"

    @classmethod
    def is_available(cls) -> bool:
        from pycaret.steps._sentence_embeddings import sentence_transformers_installed

        return sentence_transformers_installed()

    @classmethod
    def param_schema(cls) -> list[ParameterCard]:
        from pycaret.steps._sentence_embeddings import DEFAULT_MODEL, allowed_models

        allowed = allowed_models()
        model_help = (
            "Pretrained model. The default is small (about 90 MB, 384 dimensions) "
            "and runs well on CPU; the multilingual one handles 50+ languages."
        )
        if allowed is None:
            model_card = ParameterCard(
                name="model_name",
                kind=ParameterKind.STRING,
                default=DEFAULT_MODEL,
                description="Hugging Face model id or local path. " + model_help,
            )
        else:
            model_card = ParameterCard(
                name="model_name",
                kind=ParameterKind.ENUM,
                default=DEFAULT_MODEL if DEFAULT_MODEL in allowed else allowed[0],
                choices=list(allowed),
                description=model_help,
            )
        return [
            model_card,
            ParameterCard(
                name="revision",
                kind=ParameterKind.STRING,
                default=None,
                description=(
                    "Optional full 40-character Hub commit sha. Empty uses the latest; "
                    "either way the commit loaded at fit is pinned for predictions."
                ),
            ),
            ParameterCard(
                name="batch_size",
                kind=ParameterKind.INT,
                default=32,
                minimum=1,
                description="Texts encoded per batch; lower it if memory is tight.",
            ),
            ParameterCard(
                name="normalize",
                kind=ParameterKind.BOOL,
                default=True,
                description="Scale each vector to unit length (cosine-friendly).",
            ),
        ]

    @classmethod
    def validate_params(cls, params: dict[str, Any]) -> str | None:
        from pycaret.steps._sentence_embeddings import (
            DEFAULT_MODEL,
            check_model_allowed,
            check_revision_allowed,
        )

        error = check_revision_allowed(params.get("revision"))
        if error is not None:
            return error
        return check_model_allowed(str(params.get("model_name") or DEFAULT_MODEL))

    @classmethod
    def build(cls, params: dict[str, Any]) -> Any:
        cls.require_available()
        error = cls.validate_params(params)
        if error is not None:
            raise ValueError(f"step type {cls.id!r}: {error}")
        from pycaret.steps._sentence_embeddings import (
            DEFAULT_MODEL,
            SentenceEmbeddingTransformer,
        )

        return SentenceEmbeddingTransformer(
            model_name=str(params.get("model_name") or DEFAULT_MODEL),
            batch_size=int(params.get("batch_size", 32)),
            normalize=bool(params.get("normalize", True)),
            revision=params.get("revision") or None,
        )
