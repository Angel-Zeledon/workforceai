"""The ONNX embedder, its cache and its time budget (with a generated fake model)."""

from __future__ import annotations

import io
import threading

import numpy as np
import pytest
from _images_kit import colour_entries, fake_model, image_bytes

from pycaret_server.images.errors import ImageError


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(tmp_path / "model" / "m.onnx"))
    monkeypatch.setenv("PYCARET_IMAGES_BATCH_SIZE", "4")
    from pycaret_server.config import get_settings
    from pycaret_server.images.embedder import reset_embedder
    from pycaret_server.storage import reset_for_tests

    get_settings.cache_clear()
    reset_for_tests()
    reset_embedder()
    fake_model(tmp_path / "model" / "m.onnx")
    yield tmp_path
    reset_embedder()
    get_settings.cache_clear()


def _write_source(n_per_class: int = 4):
    """A stored image source of colour classes; returns (base uri, manifest)."""
    import tempfile
    from pathlib import Path

    from _images_kit import make_zip

    from pycaret_server.images import store
    from pycaret_server.images.ingest import IngestLimits, ingest_zip
    from pycaret_server.images.limits import ingest_limits  # noqa: F401

    with tempfile.TemporaryDirectory() as tmp:
        z = Path(tmp) / "a.zip"
        z.write_bytes(make_zip(colour_entries(n_per_class)))
        res = ingest_zip(
            z,
            Path(tmp) / "files",
            IngestLimits(500, 2_000_000, 1_000_000, 10**8, 1000, 200, 20),
        )
        manifest = {
            "classes": res.classes,
            "images": [
                {"sha256": i.sha256, "label": i.label, "name": i.name, "w": i.width, "h": i.height}
                for i in res.images
            ],
        }
        uri = store.write_source("ws1", "src1", Path(tmp) / "files", manifest)
    return uri[: -len("/manifest.json")], manifest


def test_embedder_unit_norm_and_separates_colours(env):
    from pycaret_server.images.embedder import decode_jpeg, get_embedder
    from pycaret_server.images.sniff import normalize_image

    emb = get_embedder()
    assert emb.info.dim == 3
    assert emb.info.model_id.startswith("fake-colour-")
    vecs = {}
    for name, colour in (("red", (210, 40, 40)), ("blue", (40, 60, 220))):
        n = normalize_image(image_bytes(colour), max_pixels=10**6, max_bytes=10**6)
        vecs[name] = emb.embed_arrays(decode_jpeg(n.data)[None])[0]
        assert abs(np.linalg.norm(vecs[name]) - 1) < 1e-5
    assert float(vecs["red"] @ vecs["blue"]) < 0.5
    again = emb.embed_arrays(decode_jpeg(n.data)[None])[0]
    assert np.allclose(again, vecs["blue"])


def test_preprocess_matches_the_model_card_shape(env):
    from PIL import Image

    from pycaret_server.images.embedder import CROP, preprocess

    out = preprocess(Image.new("RGB", (500, 300), (255, 255, 255)))
    assert out.shape == (3, CROP, CROP) and out.dtype == np.float32
    assert abs(out[0].mean() - (1 - 0.485) / 0.229) < 1e-3


def test_missing_model_is_a_coded_503(tmp_path, monkeypatch):
    monkeypatch.setenv("PYCARET_IMAGES_MODEL_PATH", str(tmp_path / "nope.onnx"))
    from pycaret_server.config import get_settings
    from pycaret_server.images.embedder import get_embedder, model_available, reset_embedder

    get_settings.cache_clear()
    reset_embedder()
    assert model_available() is False
    with pytest.raises(ImageError) as exc:
        get_embedder()
    assert (exc.value.code, exc.value.status) == ("image_model_unavailable", 503)
    get_settings.cache_clear()


def test_swapped_model_file_is_refused(env):
    from pycaret_server.images.embedder import get_embedder, reset_embedder

    path = env / "model" / "m.onnx"
    fake_model(path)  # writes a manifest with the right hash
    path.write_bytes(path.read_bytes() + b"\x00")  # tamper after the manifest
    reset_embedder()
    with pytest.raises(ImageError) as exc:
        get_embedder()
    assert exc.value.code == "image_model_unavailable"


def test_embed_source_caches_per_sha_and_resumes_after_the_budget(env, monkeypatch):
    from pycaret_server.images import features
    from pycaret_server.images.embedder import get_embedder

    base, manifest = _write_source(4)  # 12 images, batches of 4
    real = get_embedder()
    clock = [0.0]

    class Slow:
        info = real.info

        def embed_arrays(self, batch):
            clock[0] += 3.0
            return real.embed_arrays(batch)

    monkeypatch.setattr(features.time, "monotonic", lambda: clock[0])
    with pytest.raises(ImageError) as exc:
        features.embed_source(base, manifest, embedder=Slow(), deadline=5.0)
    assert exc.value.code == "image_embed_time_budget"
    assert exc.value.params["done"] == 8  # two batches before the clock passed 5
    vectors, stats = features.embed_source(base, manifest, embedder=Slow())
    assert (stats["cached"], stats["embedded"]) == (8, 4)
    assert len(vectors) == 12
    vectors, stats = features.embed_source(base, manifest, embedder=Slow())
    assert (stats["cached"], stats["embedded"]) == (12, 0)


def test_feature_csv_has_label_sha_and_one_row_per_image(env):
    import pandas as pd

    from pycaret_server.images import features
    from pycaret_server.images.embedder import get_embedder

    base, manifest = _write_source(3)
    emb = get_embedder()
    vectors, _ = features.embed_source(base, manifest, embedder=emb)
    path = env / "f.csv"
    rows, cols = features.write_feature_csv(path, manifest, vectors, emb.info.dim)
    df = pd.read_csv(path)
    assert rows == len(df) == 9
    assert cols == ["label", "image_sha256", "emb_0", "emb_1", "emb_2"]
    assert set(df["label"]) == {"red", "green", "blue"}
    assert df["image_sha256"].is_unique


def test_one_unreadable_stored_file_is_skipped_not_fatal(env):
    from pycaret_server.images import features, store
    from pycaret_server.images.embedder import get_embedder
    from pycaret_server.storage import get_object_store

    base, manifest = _write_source(3)
    victim = manifest["images"][0]["sha256"]
    get_object_store().put_bytes(
        store.source_key_from_base(base, "files", f"{victim}.jpg"), b"not a jpeg"
    )
    vectors, stats = features.embed_source(base, manifest, embedder=get_embedder())
    assert stats["skipped"] == 1 and len(vectors) == 8


def test_ingest_slots_never_exceed_the_limit(env, monkeypatch):
    monkeypatch.setenv("PYCARET_IMAGES_INGEST_PER_WORKSPACE", "2")
    monkeypatch.setenv("PYCARET_IMAGES_INGEST_GLOBAL", "3")
    from pycaret_server.config import get_settings
    from pycaret_server.images.limits import ingest_slot

    get_settings.cache_clear()
    live, peak, refused = [0], [0], [0]
    lock = threading.Lock()
    barrier = threading.Barrier(8)

    def work(ws: str) -> None:
        barrier.wait()
        try:
            with ingest_slot(ws):
                with lock:
                    live[0] += 1
                    peak[0] = max(peak[0], live[0])
                threading.Event().wait(0.05)
                with lock:
                    live[0] -= 1
        except ImageError as exc:
            assert exc.code == "image_ingest_busy" and exc.status == 429
            with lock:
                refused[0] += 1

    threads = [threading.Thread(target=work, args=(f"w{i % 2}",)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert peak[0] <= 3
    assert refused[0] >= 1
    with ingest_slot("w0"), ingest_slot("w0"):  # both released: slots are free again
        pass


def test_real_model_if_present():
    """Slow check with the shipped DINOv2 file; skipped where it is not installed."""
    import os
    from pathlib import Path

    path = Path(os.environ.get("PYCARET_IMAGES_MODEL_PATH", "/opt/models/dinov2-small.onnx"))
    if not path.is_file():
        pytest.skip("the real embedding model is not installed here")
    from PIL import Image

    from pycaret_server.config import get_settings
    from pycaret_server.images.embedder import get_embedder, reset_embedder

    get_settings.cache_clear()
    reset_embedder()
    emb = get_embedder()
    assert emb.info.dim == 384
    assert emb.info.sha256 == "83141175ec78b4ff9a2bb58a4c7c264ba0054d1c2e122e5a8114b79a8d4179ea"
    from pycaret_server.images.embedder import preprocess

    a = preprocess(Image.open(io.BytesIO(image_bytes((200, 30, 30), size=(300, 200)))))
    b = preprocess(Image.open(io.BytesIO(image_bytes((30, 30, 200), size=(300, 200)))))
    va, vb = emb.embed_arrays(np.stack([a, b]))
    assert abs(float(va @ va) - 1) < 1e-4 and float(va @ vb) < 0.99
