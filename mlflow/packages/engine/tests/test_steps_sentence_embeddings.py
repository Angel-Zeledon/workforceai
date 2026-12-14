"""``sentence_embeddings`` step (optional ``pycaret[text]`` extra).

Most tests replace ``sentence_transformers`` with a tiny fake module so they
run (fast, offline) whether or not the extra is installed. The tests at the
bottom use the real library and download the default model from the Hub;
they run only with the extra installed AND ``PYCARET_RUN_TEXT_MODEL_TESTS=1``.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import pickle
import re
import sys
import types

import numpy as np
import pandas as pd
import pytest
from pycaret.steps import _sentence_embeddings as se
from pycaret.steps.base import MissingStepExtraError, get_step
from pycaret.steps.compiler import StepValidationError, compile_pipeline_spec, simulate_schema

HAS_TEXT_EXTRA = importlib.util.find_spec("sentence_transformers") is not None
RUN_REAL_MODEL = HAS_TEXT_EXTRA and os.environ.get("PYCARET_RUN_TEXT_MODEL_TESTS") == "1"
real_model = pytest.mark.skipif(
    not RUN_REAL_MODEL,
    reason="needs the 'text' extra and PYCARET_RUN_TEXT_MODEL_TESTS=1 (downloads a model)",
)

TEXTS = ["great product loved it", "terrible experience", "average quality", "great value"]


class _FakeModel:
    """Deterministic stand-in for ``SentenceTransformer``."""

    instances: list[_FakeModel] = []
    width = 3

    def __init__(
        self,
        model_name: str,
        device: str = "cpu",
        cache_folder: str | None = None,
        revision: str | None = None,
        **kwargs,
    ):
        self.model_name = model_name
        self.device = device
        self.cache_folder = cache_folder
        self.revision = revision
        self.kwargs = kwargs
        self.encode_calls: list[dict] = []
        _FakeModel.instances.append(self)

    def get_sentence_embedding_dimension(self) -> int:
        return self.width

    def encode(self, texts, **kwargs):
        self.encode_calls.append({**kwargs, "n": len(texts)})
        rows = [[len(t), t.count(" "), 1.0, 0.0][: self.width] for t in texts]
        return np.array(rows, dtype=np.float32)


class _NoDimModel(_FakeModel):
    """A model without ``get_sentence_embedding_dimension``."""

    get_sentence_embedding_dimension = None  # type: ignore[assignment]


@pytest.fixture
def fake_st(monkeypatch):
    """Install a fake ``sentence_transformers`` module and empty the cache."""
    mod = types.ModuleType("sentence_transformers")
    mod.__spec__ = importlib.machinery.ModuleSpec("sentence_transformers", None)
    mod.SentenceTransformer = _FakeModel
    monkeypatch.setitem(sys.modules, "sentence_transformers", mod)
    # Fit never asks the Hub; make any attempt fail loudly.
    hub = types.ModuleType("huggingface_hub")

    class _NoNetwork:
        def __init__(self, *a, **kw):
            raise AssertionError("the Hub was contacted")

    hub.HfApi = _NoNetwork
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.delenv(se.ALLOWLIST_ENV_VAR, raising=False)
    _FakeModel.instances = []
    _FakeModel.width = 3
    se.clear_model_cache()
    yield mod
    se.clear_model_cache()


@pytest.fixture
def no_st(monkeypatch):
    """Make ``sentence_transformers`` look uninstalled, even if it is."""
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setattr(se, "sentence_transformers_installed", lambda: False)
    se.clear_model_cache()
    yield
    se.clear_model_cache()


# ---------------------------------------------------------------- catalogue


def test_card_declares_the_text_extra_and_cpu_default_model():
    card = get_step("sentence_embeddings").to_card()
    assert card.category == "text"
    assert card.requires_extra == "text"
    assert card.applicable_dtypes == ["text"]
    params = {p.name: p for p in card.param_schema}
    assert params["model_name"].default == "sentence-transformers/all-MiniLM-L6-v2"
    assert params["revision"].default is None
    assert params["batch_size"].default == 32
    assert params["normalize"].default is True
    assert "pycaret[text]" in card.description


def test_card_available_tracks_the_installed_extra(fake_st):
    assert get_step("sentence_embeddings").to_card().available is True


def test_card_unavailable_without_extra(no_st):
    card = get_step("sentence_embeddings").to_card()
    assert card.available is False
    assert card.to_dict()["available"] is False
    assert card.to_dict()["requires_extra"] == "text"


def test_steps_without_extras_report_available():
    card = get_step("tfidf").to_card()
    assert card.available is True
    assert card.requires_extra is None


# ---------------------------------------------------------------- missing extra


def test_build_without_extra_raises_clear_error(no_st):
    with pytest.raises(MissingStepExtraError, match=r"pip install 'pycaret\[text\]'"):
        get_step("sentence_embeddings").build({})


def test_missing_extra_error_is_an_import_error(no_st):
    with pytest.raises(ImportError):
        get_step("sentence_embeddings").build({})


def test_loading_model_without_extra_raises_clear_error(no_st):
    with pytest.raises(MissingStepExtraError, match="sentence-transformers"):
        se.load_sentence_model("any-model")


def test_validation_flags_missing_extra_before_any_run(no_st):
    steps = [{"id": "emb", "type": "sentence_embeddings", "columns": ["review"]}]
    with pytest.raises(StepValidationError) as exc:
        simulate_schema(steps, ["review", "y"])
    assert exc.value.step_id == "emb"
    assert "pycaret[text]" in exc.value.message


# ---------------------------------------------------------------- with (fake) extra


def test_transformer_encodes_texts_to_dense_matrix(fake_st, tmp_path):
    tr = get_step("sentence_embeddings").build({"batch_size": 8, "normalize": False})
    tr.set_params(cache_folder=str(tmp_path))
    out = tr.fit(pd.Series(TEXTS)).transform(pd.Series(TEXTS))
    assert out.shape == (4, 3)
    assert out.dtype == np.float64
    model = _FakeModel.instances[0]
    assert model.device == "cpu"
    assert model.encode_calls[-1]["batch_size"] == 8
    assert model.encode_calls[-1]["normalize_embeddings"] is False
    assert model.encode_calls[-1]["show_progress_bar"] is False


def test_missing_values_become_empty_strings(fake_st, tmp_path):
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path))
    out = tr.fit(TEXTS).transform(pd.Series(["a b", None, np.nan]))
    assert out[:, 0].tolist() == [3.0, 0.0, 0.0]


def test_model_loaded_once_per_process(fake_st, tmp_path):
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path))
    tr.fit(TEXTS).transform(TEXTS)
    se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    assert len(_FakeModel.instances) == 1


def test_download_cache_folder_is_persistent_and_overridable(fake_st, tmp_path, monkeypatch):
    target = tmp_path / "models"
    monkeypatch.setenv(se.CACHE_ENV_VAR, str(target))
    assert se.default_cache_folder() == target
    se.load_sentence_model("m")
    assert _FakeModel.instances[0].cache_folder == str(target)
    assert target.is_dir()


def test_default_cache_folder_is_under_user_cache(monkeypatch):
    monkeypatch.delenv(se.CACHE_ENV_VAR, raising=False)
    assert se.default_cache_folder().parts[-3:] == (".cache", "pycaret", "sentence-transformers")


def test_pickled_transformer_does_not_carry_the_model(fake_st, tmp_path):
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    blob = pickle.dumps(tr)
    assert b"_FakeModel" not in blob
    se.clear_model_cache()
    restored = pickle.loads(blob)
    assert restored.transform(TEXTS).shape == (4, 3)


def test_feature_names_are_prefixed_with_the_column(fake_st, tmp_path):
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    assert list(tr.get_feature_names_out(["review"])) == [
        "review_emb_0",
        "review_emb_1",
        "review_emb_2",
    ]


def test_compiled_pipeline_replaces_text_column_with_embeddings(fake_st, tmp_path, monkeypatch):
    monkeypatch.setenv(se.CACHE_ENV_VAR, str(tmp_path))
    # Long enough for the dtype inference to call it free text (a handful of
    # short strings reads as a categorical column and the step skips it).
    reviews = [f"{t} and we would happily buy it again next month" for t in TEXTS]
    df = pd.DataFrame({"review": reviews, "n": [1.0, 2.0, 3.0, 4.0]})
    steps = [
        {
            "id": "emb",
            "type": "sentence_embeddings",
            "columns": ["review"],
            "params": {},
            "enabled": True,
        }
    ]
    out = compile_pipeline_spec(steps, list(df.columns)).fit_transform(df)
    assert out.shape == (4, 4)
    assert {"review_emb_0", "review_emb_1", "review_emb_2", "n"} == set(out.columns)


# ---------------------------------------------------------------- allowlist


def test_model_allowlist_defaults_to_two_small_models(monkeypatch):
    monkeypatch.delenv(se.ALLOWLIST_ENV_VAR, raising=False)
    assert se.allowed_models() == (
        "sentence-transformers/all-MiniLM-L6-v2",
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    )
    params = {p.name: p for p in get_step("sentence_embeddings").param_schema()}
    assert params["model_name"].kind == "enum"
    assert params["model_name"].choices == list(se.allowed_models())


def test_model_allowlist_from_env_and_wildcard(monkeypatch):
    monkeypatch.setenv(se.ALLOWLIST_ENV_VAR, " a/b , c/d ")
    assert se.allowed_models() == ("a/b", "c/d")
    assert se.check_model_allowed("a/b") is None
    assert "PYCARET_TEXT_MODEL_ALLOWLIST" in se.check_model_allowed("x/huge")
    monkeypatch.setenv(se.ALLOWLIST_ENV_VAR, "*")
    assert se.allowed_models() is None
    assert se.check_model_allowed("x/huge") is None
    params = {p.name: p for p in get_step("sentence_embeddings").param_schema()}
    assert params["model_name"].kind == "string"


def test_validation_rejects_model_outside_allowlist(fake_st):
    steps = [
        {
            "id": "emb",
            "type": "sentence_embeddings",
            "columns": ["review"],
            "params": {"model_name": "someone/ten-gigabyte-model"},
        }
    ]
    with pytest.raises(StepValidationError) as exc:
        simulate_schema(steps, ["review", "y"])
    assert exc.value.step_id == "emb"
    # The catalogue marks model_name as an enum, so the generic parameter check
    # (a coded step_param_choice) answers before the step's own allowlist check.
    assert exc.value.code == "step_param_choice"
    assert "model_name" in exc.value.message
    assert "someone/ten-gigabyte-model" in exc.value.message


def test_validation_rejects_non_string_revision(fake_st):
    steps = [
        {
            "id": "emb",
            "type": "sentence_embeddings",
            "columns": ["review"],
            "params": {"revision": 3},
        }
    ]
    with pytest.raises(StepValidationError, match="revision"):
        simulate_schema(steps, ["review"])


def test_build_and_fit_reject_model_outside_allowlist(fake_st, tmp_path):
    with pytest.raises(ValueError, match="not in the allowed text models"):
        get_step("sentence_embeddings").build({"model_name": "x/huge"})
    tr = se.SentenceEmbeddingTransformer(model_name="x/huge", cache_folder=str(tmp_path))
    with pytest.raises(ValueError, match="not in the allowed text models"):
        tr.fit(TEXTS)
    assert _FakeModel.instances == []


# ---------------------------------------------------------------- pinning


_PIN = se.DEFAULT_PINNED_REVISIONS[se.DEFAULT_MODEL]


def test_fit_pins_the_allowlist_revision_and_transform_reuses_it(fake_st, tmp_path):
    tr = get_step("sentence_embeddings").build({})
    tr.set_params(cache_folder=str(tmp_path))
    tr.fit(TEXTS)
    assert tr.revision_ == _PIN
    assert _FakeModel.instances[0].revision == _PIN
    se.clear_model_cache()
    restored = pickle.loads(pickle.dumps(tr))
    restored.transform(TEXTS)
    assert _FakeModel.instances[-1].revision == _PIN


_SHA = "0123456789abcdef0123456789abcdef01234567"


def test_explicit_revision_is_passed_through(fake_st, tmp_path):
    tr = get_step("sentence_embeddings").build({"revision": _SHA})
    tr.set_params(cache_folder=str(tmp_path))
    tr.fit(TEXTS)
    assert tr.revision_ == _SHA
    assert _FakeModel.instances[0].revision == _SHA


@pytest.mark.parametrize(
    "revision",
    ["refs/pr/1", "main", "v1.0", "0123456789abcdef", _SHA.upper(), _SHA + "0", " " + _SHA],
)
def test_validation_rejects_revisions_that_are_not_a_commit_sha(fake_st, revision):
    """Branches, tags and ``refs/pr/*`` move or are written by third parties."""
    steps = [
        {
            "id": "emb",
            "type": "sentence_embeddings",
            "columns": ["review"],
            "params": {"revision": revision},
        }
    ]
    with pytest.raises(StepValidationError, match="40-character commit sha"):
        simulate_schema(steps, ["review"])
    with pytest.raises(ValueError, match="40-character commit sha"):
        get_step("sentence_embeddings").build({"revision": revision})


@pytest.mark.parametrize("revision", [None, "", _SHA])
def test_validation_accepts_an_empty_revision_or_a_commit_sha(fake_st, revision):
    step = get_step("sentence_embeddings")
    assert step.validate_params({"revision": revision}) is None


def test_fit_rejects_a_revision_that_is_not_a_commit_sha(fake_st, tmp_path):
    """The transformer itself refuses a moving ref, not only the step card."""
    tr = se.SentenceEmbeddingTransformer(revision="refs/pr/7", cache_folder=str(tmp_path))
    with pytest.raises(ValueError, match="40-character commit sha"):
        tr.fit(TEXTS)
    assert _FakeModel.instances == []


def test_models_load_safetensors_weights_only(fake_st, tmp_path, monkeypatch):
    monkeypatch.delenv(se.ALLOW_PICKLE_WEIGHTS_ENV_VAR, raising=False)
    se.load_sentence_model(cache_folder=tmp_path)
    assert _FakeModel.instances[0].kwargs["model_kwargs"] == {"use_safetensors": True}
    assert _FakeModel.instances[0].kwargs.get("trust_remote_code", False) is False


def test_operator_can_allow_pickle_weights(fake_st, tmp_path, monkeypatch):
    monkeypatch.setenv(se.ALLOW_PICKLE_WEIGHTS_ENV_VAR, "1")
    se.load_sentence_model(cache_folder=tmp_path)
    assert "model_kwargs" not in _FakeModel.instances[0].kwargs


def test_default_models_are_pinned_to_commit_shas():
    for model in se.DEFAULT_ALLOWED_MODELS:
        assert re.fullmatch(r"[0-9a-f]{40}", se.DEFAULT_PINNED_REVISIONS[model])


def test_empty_revision_means_the_allowlist_pin_not_a_branch(fake_st, tmp_path, monkeypatch):
    """Empty is deterministic: the pinned commit, with no Hub lookup."""
    model = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    assert se.effective_revision(model, None) == se.DEFAULT_PINNED_REVISIONS[model]
    assert se.effective_revision(model, "") == se.DEFAULT_PINNED_REVISIONS[model]
    tr = se.SentenceEmbeddingTransformer(model_name=model, cache_folder=str(tmp_path))
    tr.fit(TEXTS)
    assert tr.revision_ == se.DEFAULT_PINNED_REVISIONS[model]
    assert _FakeModel.instances[0].revision == se.DEFAULT_PINNED_REVISIONS[model]


def test_operator_allowlist_entries_carry_their_pin(fake_st, monkeypatch):
    monkeypatch.setenv(se.ALLOWLIST_ENV_VAR, f"org/pinned@{_SHA}, org/unpinned, {se.DEFAULT_MODEL}")
    assert se.allowed_models() == ("org/pinned", "org/unpinned", se.DEFAULT_MODEL)
    assert se.effective_revision("org/pinned", None) == _SHA
    # A default model listed without a pin keeps its built-in pin.
    assert se.effective_revision(se.DEFAULT_MODEL, None) == _PIN
    step = get_step("sentence_embeddings")
    assert step.validate_params({"model_name": "org/pinned"}) is None
    error = step.validate_params({"model_name": "org/unpinned"})
    assert "no pinned revision" in error and "commit sha" in error
    assert step.validate_params({"model_name": "org/unpinned", "revision": _SHA}) is None


def test_wildcard_allowlist_needs_a_sha_for_hub_models_but_not_local_paths(
    fake_st, monkeypatch, tmp_path
):
    monkeypatch.setenv(se.ALLOWLIST_ENV_VAR, "*")
    step = get_step("sentence_embeddings")
    assert "no pinned revision" in step.validate_params({"model_name": "org/any"})
    assert step.validate_params({"model_name": "org/any", "revision": _SHA}) is None
    assert step.validate_params({"model_name": str(tmp_path)}) is None
    tr = se.SentenceEmbeddingTransformer(model_name=str(tmp_path), cache_folder=str(tmp_path))
    tr.fit(TEXTS)
    assert tr.revision_ is None


@pytest.mark.parametrize("revision", ["main", "master", "v2.0", "dev"])
def test_branch_or_tag_names_get_a_message_asking_for_a_commit_sha(fake_st, revision):
    error = get_step("sentence_embeddings").validate_params({"revision": revision})
    assert "branch or tag" in error
    assert "40-character commit sha" in error


def test_transform_rejects_a_width_change_since_fit(fake_st, tmp_path):
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    _FakeModel.width = 4
    se.clear_model_cache()
    with pytest.raises(ValueError, match="width 4.*fitted with width 3"):
        tr.transform(TEXTS)


# ---------------------------------------------------------------- embedding cache


def _encoded_texts(model: _FakeModel) -> int:
    return sum(c["n"] for c in model.encode_calls)


def test_transform_reuses_vectors_of_texts_it_already_encoded(fake_st, tmp_path):
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    model = _FakeModel.instances[0]
    first = tr.transform(TEXTS)
    # predict then predict_proba on the same rows: encoded once.
    second = tr.transform(pd.Series(TEXTS))
    assert np.array_equal(first, second)
    assert _encoded_texts(model) == len(TEXTS)
    # Only the new text is encoded; duplicates in one batch are encoded once.
    out = tr.transform(["brand new text", TEXTS[0], "brand new text"])
    assert _encoded_texts(model) == len(TEXTS) + 1
    assert np.array_equal(out[0], out[2]) and np.array_equal(out[1], first[0])
    # The returned matrix is a copy: mutating it does not poison the cache.
    out[:] = -1.0
    assert np.array_equal(tr.transform(TEXTS), first)


def test_embedding_cache_is_cleared_by_fit_and_by_param_changes(fake_st, tmp_path):
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    model = _FakeModel.instances[0]
    tr.transform(TEXTS)
    tr.fit(TEXTS)
    tr.transform(TEXTS)
    assert _encoded_texts(model) == 2 * len(TEXTS)
    tr.set_params(normalize=False)
    tr.transform(TEXTS)
    assert _encoded_texts(model) == 3 * len(TEXTS)
    assert model.encode_calls[-1]["normalize_embeddings"] is False


def test_embedding_cache_is_bounded_and_not_pickled(fake_st, tmp_path, monkeypatch):
    monkeypatch.setattr(se, "EMBEDDING_CACHE_MAX_TEXTS", 3)
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    out = tr.transform(TEXTS)
    assert out.shape == (4, 3)
    assert list(tr._embedding_cache) == TEXTS[1:]
    restored = pickle.loads(pickle.dumps(tr))
    assert not any(k.startswith("_embedding_cache") for k in vars(restored))
    # The live instance keeps its cache after being pickled.
    assert len(tr._embedding_cache) == 3
    assert np.array_equal(restored.transform(TEXTS), out)


def test_cloned_transformer_starts_without_a_cache(fake_st, tmp_path):
    from sklearn.base import clone

    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    tr.transform(TEXTS)
    assert not hasattr(clone(tr), "_embedding_cache")


# ---------------------------------------------------------------- robustness


def test_fit_falls_back_to_probe_without_dimension_method(fake_st, tmp_path):
    fake_st.SentenceTransformer = _NoDimModel
    tr = se.SentenceEmbeddingTransformer(cache_folder=str(tmp_path)).fit(TEXTS)
    assert tr.n_features_out_ == 3


def test_pandas_na_values_become_empty_strings():
    s = pd.Series(["a b", pd.NA, None], dtype="string")
    assert se._as_texts(s) == ["a b", "", ""]
    assert se._as_texts([None, float("nan"), pd.NaT, "x"]) == ["", "", "", "x"]


def test_first_download_does_not_block_other_models(fake_st, tmp_path):
    lock_a = se._key_lock(("a", None, "cpu", str(tmp_path)))
    with lock_a:  # a slow first-time load of model "a" in another thread
        se.load_sentence_model("b", cache_folder=tmp_path)
    assert [m.model_name for m in _FakeModel.instances] == ["b"]


# ---------------------------------------------------------------- real extra


@real_model
def test_real_default_model_embeds_on_cpu(tmp_path, monkeypatch):  # pragma: no cover
    monkeypatch.setenv(se.CACHE_ENV_VAR, str(tmp_path))
    se.clear_model_cache()
    tr = get_step("sentence_embeddings").build({})
    out = tr.fit(TEXTS).transform(TEXTS)
    assert out.shape == (4, 384)
    assert np.allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-4)
    assert tr.revision_ == se.DEFAULT_PINNED_REVISIONS[se.DEFAULT_MODEL]
    se.clear_model_cache()


@real_model
def test_real_extra_reports_available():  # pragma: no cover
    assert get_step("sentence_embeddings").to_card().available is True


# ------------------------------------------------------- download timeout


def test_download_timeout_env_parsing(monkeypatch):
    monkeypatch.delenv(se.DOWNLOAD_TIMEOUT_ENV_VAR, raising=False)
    assert se.download_timeout_s() == se.DEFAULT_DOWNLOAD_TIMEOUT_S == 300.0
    monkeypatch.setenv(se.DOWNLOAD_TIMEOUT_ENV_VAR, "12.5")
    assert se.download_timeout_s() == 12.5
    for bad in ("abc", "0", "-3", "inf", ""):
        monkeypatch.setenv(se.DOWNLOAD_TIMEOUT_ENV_VAR, bad)
        assert se.download_timeout_s() == se.DEFAULT_DOWNLOAD_TIMEOUT_S


def test_hung_download_raises_classified_timeout(fake_st, monkeypatch):
    import threading

    release = threading.Event()

    class _Hang(_FakeModel):
        def __init__(self, *a, **kw):
            release.wait(10)
            super().__init__(*a, **kw)

    fake_st.SentenceTransformer = _Hang
    monkeypatch.setenv(se.DOWNLOAD_TIMEOUT_ENV_VAR, "0.2")
    with pytest.raises(se.ModelDownloadTimeoutError, match="timed out after 0.2s") as ei:
        se.load_sentence_model("sentence-transformers/all-MiniLM-L6-v2")
    assert isinstance(ei.value, TimeoutError)
    release.set()
    # The abandoned load thread now builds its model; wait for it so it cannot
    # add a late instance to the next test's count.
    for t in threading.enumerate():
        if t.name == "pycaret-text-model-load":
            t.join(5)


def test_load_errors_propagate_unchanged(fake_st, monkeypatch):
    class _Boom(_FakeModel):
        def __init__(self, *a, **kw):
            raise OSError("no route to host")

    fake_st.SentenceTransformer = _Boom
    with pytest.raises(OSError, match="no route"):
        se.load_sentence_model("sentence-transformers/all-MiniLM-L6-v2")


def test_fast_load_is_cached_within_timeout(fake_st):
    a = se.load_sentence_model("sentence-transformers/all-MiniLM-L6-v2")
    b = se.load_sentence_model("sentence-transformers/all-MiniLM-L6-v2")
    # Count only plain fakes: a model abandoned by the hung-download test above
    # (a ``_Hang``) may still finish building on its own thread.
    built = [m for m in _FakeModel.instances if type(m) is _FakeModel]
    assert a is b and len(built) == 1
