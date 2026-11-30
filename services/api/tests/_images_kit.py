"""Helpers of the vision tests: tiny images, zips, and a fake ONNX embedding model.

The fake model maps an image to the mean of each colour channel, so images of
one dominant colour are linearly separable, with no weights file needed.
"""

from __future__ import annotations

import io
import random
import zipfile
from pathlib import Path

CLASS_COLOURS = {"red": (210, 40, 40), "green": (40, 200, 60), "blue": (40, 60, 220)}


def fake_model(path: Path, *, with_manifest: bool = True) -> Path:
    """Write ``model.onnx`` (+ ``manifest.json``): CLS = mean colour per channel."""
    import json

    import numpy as np
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    inp = helper.make_tensor_value_info(
        "pixel_values", TensorProto.FLOAT, ["batch_size", 3, "height", "width"]
    )
    out = helper.make_tensor_value_info(
        "last_hidden_state", TensorProto.FLOAT, ["batch_size", 1, 3]
    )
    shape = numpy_helper.from_array(np.array([0, 1, 3], dtype=np.int64), name="shape")
    nodes = [
        helper.make_node("ReduceMean", ["pixel_values"], ["m"], axes=[2, 3], keepdims=1),
        helper.make_node("Reshape", ["m", "shape"], ["last_hidden_state"]),
    ]
    graph = helper.make_graph(nodes, "fake_embed", [inp], [out], initializer=[shape])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.checker.check_model(model)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(model.SerializeToString())
    if with_manifest:
        import hashlib

        (path.parent / "manifest.json").write_text(
            json.dumps(
                {
                    "id": "fake-colour",
                    "name": "Fake colour model",
                    "licence": "test only",
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            ),
            encoding="utf-8",
        )
    return path


def image_bytes(
    colour: tuple[int, int, int] = (200, 30, 30),
    *,
    fmt: str = "JPEG",
    size: tuple[int, int] = (64, 48),
    seed: int = 0,
    exif: bytes | None = None,
    mode: str = "RGB",
) -> bytes:
    from PIL import Image

    rng = random.Random(seed)
    im = Image.new("RGB", size, colour)
    px = im.load()
    for _ in range(size[0] * size[1] // 4):  # grain, so seeds give different bytes
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        d = rng.randint(-25, 25)
        r, g, b = colour
        px[x, y] = (max(0, min(255, r + d)), max(0, min(255, g + d)), max(0, min(255, b + d)))
    if mode != "RGB":
        im = im.convert(mode)
    buf = io.BytesIO()
    kw = {"exif": exif} if exif and fmt == "JPEG" else {}
    im.save(buf, format=fmt, **kw)
    return buf.getvalue()


def make_zip(entries: dict[str, bytes], *, compression: int = zipfile.ZIP_STORED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def colour_entries(per_class: int = 12, *, prefix: str = "") -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for label, colour in CLASS_COLOURS.items():
        for i in range(per_class):
            out[f"{prefix}{label}/{label}-{i:02d}.jpg"] = image_bytes(
                colour, seed=i * 31 + ord(label[0]), size=(48 + i % 5, 40)
            )
    return out


def colour_zip(per_class: int = 12, *, prefix: str = "") -> bytes:
    return make_zip(colour_entries(per_class, prefix=prefix))
