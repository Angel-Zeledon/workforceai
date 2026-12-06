"""ONNX Runtime CPU image embeddings (no torch at runtime).

One process-wide session of the pinned model (see ``infra/models/``). The
vector of an image is the CLS token of the last hidden state, L2 normalised.
Preprocessing matches the model card: resize the short side to 256 (bicubic),
centre crop 224, scale to [0, 1], ImageNet mean and std.

The model file is re-hashed once at first load and compared with its
manifest, so a swapped file is refused rather than served.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from pycaret_server.config import get_settings
from pycaret_server.images.errors import ImageError

RESIZE = 256
CROP = 224
_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(3, 1, 1)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(3, 1, 1)


@dataclass(frozen=True)
class ModelInfo:
    model_id: str
    sha256: str
    dim: int
    name: str
    licence: str


def _unavailable(why: str) -> ImageError:
    return ImageError(
        "image_model_unavailable",
        f"the image model is not installed on this server ({why})",
        status=503,
    )


def preprocess(im: Any) -> np.ndarray:
    """PIL image -> float32 ``[3, 224, 224]``."""
    from PIL import Image

    im = im.convert("RGB")
    w, h = im.size
    scale = RESIZE / min(w, h)
    nw, nh = max(CROP, round(w * scale)), max(CROP, round(h * scale))
    im = im.resize((nw, nh), Image.Resampling.BICUBIC)
    left, top = (nw - CROP) // 2, (nh - CROP) // 2
    im = im.crop((left, top, left + CROP, top + CROP))
    arr = np.asarray(im, dtype=np.float32).transpose(2, 0, 1) / 255.0
    return (arr - _MEAN) / _STD


def decode_jpeg(data: bytes) -> np.ndarray:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im.draft("RGB", (RESIZE * 2, RESIZE * 2))
        return preprocess(im)


class Embedder:
    """A loaded model. Thread-safe: ``InferenceSession.run`` is."""

    def __init__(self, path: Path, manifest: dict[str, Any] | None = None) -> None:
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise ImageError(
                "images_runtime_missing",
                "image support needs onnxruntime, which is not installed",
                status=503,
            ) from exc
        s = get_settings()
        # Fail closed: a manifest that names the hash is required, and the bytes
        # that were hashed are the bytes the session loads (no gap to swap the file).
        want = (manifest or {}).get("sha256")
        if not isinstance(want, str) or len(want) != 64:
            raise _unavailable("its manifest is missing or has no checksum")
        try:
            blob = path.read_bytes()
        except OSError as exc:  # e.g. PermissionError: not readable by this user
            raise _unavailable("the file cannot be read") from exc
        sha = hashlib.sha256(blob).hexdigest()
        if sha != want:
            raise _unavailable("its checksum does not match the manifest")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = s.images_threads
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # Idle threads must not spin on a shared host; keep the long-lived API
        # process small.
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.enable_cpu_mem_arena = False
        opts.enable_mem_pattern = False
        self._sess = ort.InferenceSession(
            blob, sess_options=opts, providers=["CPUExecutionProvider"]
        )
        del blob
        self._in = self._sess.get_inputs()[0].name
        self._out = self._sess.get_outputs()[0].name
        probe = self.embed_arrays(np.zeros((1, 3, CROP, CROP), dtype=np.float32))
        m = manifest or {}
        self.info = ModelInfo(
            model_id=f"{m.get('id', 'image-model')}-{sha[:8]}",
            sha256=sha,
            dim=int(probe.shape[1]),
            name=str(m.get("name", path.name)),
            licence=str(m.get("licence", "unknown")),
        )

    def embed_arrays(self, batch: np.ndarray) -> np.ndarray:
        out = self._sess.run([self._out], {self._in: batch.astype(np.float32, copy=False)})[0]
        if out.ndim == 3:
            out = out[:, 0, :]
        out = out.astype(np.float32, copy=False)
        norm = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(norm, 1e-12)


_lock = threading.Lock()
_embedder: Embedder | None = None
_embedder_key: tuple[str, float] | None = None


def model_path() -> Path:
    return Path(get_settings().images_model_path)


def _manifest(path: Path) -> dict[str, Any] | None:
    s = get_settings()
    mp = Path(s.images_model_manifest_path) if s.images_model_manifest_path else None
    if mp is None:
        mp = path.with_name("manifest.json")
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def model_available() -> bool:
    s = get_settings()
    p = model_path()
    if not (s.images_enabled and p.is_file() and os.access(p, os.R_OK)):
        return False
    m = _manifest(model_path())
    return isinstance(m, dict) and isinstance(m.get("sha256"), str)


def get_embedder() -> Embedder:
    """The shared model, loaded on first use. Raises a coded 503 when absent."""
    global _embedder, _embedder_key
    s = get_settings()
    if not s.images_enabled:
        raise ImageError(
            "image_model_unavailable", "images are turned off on this server", status=503
        )
    path = model_path()
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError as exc:
        raise _unavailable("the model file is missing") from exc
    with _lock:
        if _embedder is None or _embedder_key != key:
            _embedder = Embedder(path, _manifest(path))
            _embedder_key = key
        return _embedder


def reset_embedder() -> None:
    """For tests."""
    global _embedder, _embedder_key
    with _lock:
        _embedder, _embedder_key = None, None


def embed_pil_images(images: list[Any]) -> np.ndarray:
    """Embeddings of already decoded PIL images (the predict path)."""
    emb = get_embedder()
    batch = np.stack([preprocess(i) for i in images])
    return emb.embed_arrays(batch)
