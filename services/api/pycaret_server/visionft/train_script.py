"""Runs ON THE COMPUTE AGENT: fine-tune an image classifier or an object detector.

``python -m pycaret_server.visionft.train_script --spec JSON`` inside a dltrain job. The job's code folder
is the user's dataset archive:

* classification: ``train/<class>/*.jpg`` (and optional ``val/<class>/...``), or ``<class>/*.jpg``;
* detection: ``images/`` and ``annotations.json`` (COCO format: images, annotations, categories).

Progress lines are ``@@VF {json}`` (epoch, loss, metric); the last one carries the result. A model package
(``mymlflow-package.json``) is written to ``$MLFLOW_OUTPUT_DIR`` so the job can register it. Heavy
libraries (torch, torchvision, transformers, PIL) are imported inside the functions that need them.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from typing import Any

PREFIX = "@@VF "
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
MANIFEST = "mymlflow-package.json"


def emit(**fields: Any) -> None:
    sys.stdout.write(PREFIX + json.dumps(fields, separators=(",", ":"), default=str) + "\n")
    sys.stdout.flush()


def missing_dependencies(spec: dict[str, Any]) -> list[str]:
    import importlib.util as u

    need = ["torch", "PIL"]
    if spec["source"] == "hf":
        need.append("transformers")
    else:
        need.append("torchvision")
    return [m for m in need if u.find_spec(m) is None]


# ---------------------------------------------------------------- datasets


def find_classification(root: str, val_fraction: float, seed: int) -> tuple[list[tuple[str, int]], list[tuple[str, int]], list[str]]:
    base = os.path.join(root, "train") if os.path.isdir(os.path.join(root, "train")) else root
    classes = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)) and d not in ("val", "test", "output", "inputs"))
    if len(classes) < 2:
        raise ValueError("vision_dataset_invalid: need at least two class folders")

    def collect(folder: str) -> list[tuple[str, int]]:
        out: list[tuple[str, int]] = []
        for i, c in enumerate(classes):
            d = os.path.join(folder, c)
            if os.path.isdir(d):
                out += [(os.path.join(d, f), i) for f in sorted(os.listdir(d)) if f.lower().endswith(IMG_EXT)]
        return out

    train = collect(base)
    val_dir = os.path.join(root, "val")
    if os.path.isdir(val_dir):
        val = collect(val_dir)
    else:
        rnd = random.Random(seed)
        rnd.shuffle(train)
        k = max(1, int(len(train) * val_fraction))
        val, train = train[:k], train[k:]
    if len(train) < 2 or not val:
        raise ValueError("vision_dataset_invalid: too few images")
    return train, val, classes


def find_detection(root: str, val_fraction: float, seed: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    path = os.path.join(root, "annotations.json")
    if not os.path.isfile(path):
        raise ValueError("vision_dataset_invalid: annotations.json (COCO format) is missing")
    with open(path, encoding="utf-8") as fh:
        coco = json.load(fh)
    cats = sorted(coco["categories"], key=lambda c: c["id"])
    index = {c["id"]: i for i, c in enumerate(cats)}
    by_img: dict[int, list[dict[str, Any]]] = {}
    for a in coco.get("annotations", []):
        if a.get("iscrowd"):
            continue
        by_img.setdefault(a["image_id"], []).append({"bbox": a["bbox"], "label": index[a["category_id"]]})
    items = []
    for im in coco["images"]:
        p = os.path.join(root, "images", im["file_name"])
        if not os.path.isfile(p):
            p = os.path.join(root, im["file_name"])
        if os.path.isfile(p) and by_img.get(im["id"]):
            items.append({"path": p, "id": im["id"], "boxes": by_img[im["id"]]})
    rnd = random.Random(seed)
    rnd.shuffle(items)
    k = max(1, int(len(items) * val_fraction))
    val, train = items[:k], items[k:]
    if len(train) < 2 or not val:
        raise ValueError("vision_dataset_invalid: too few annotated images")
    return train, val, [c["name"] for c in cats]


def device() -> Any:
    import torch

    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def batches(items: list[Any], size: int, shuffle: bool, seed: int):
    idx = list(range(len(items)))
    if shuffle:
        random.Random(seed).shuffle(idx)
    for i in range(0, len(idx), size):
        yield [items[j] for j in idx[i : i + size]]


# ----------------------------------------------------------- classification


def _tv_classifier(spec: dict[str, Any], n: int) -> Any:
    import torch.nn as nn
    import torchvision

    ref = spec["ref"]
    weights = None  # torchvision pretrained weights are never offered (licence)
    model = getattr(torchvision.models, ref)(weights=weights)
    if hasattr(model, "fc"):
        model.fc = nn.Linear(model.fc.in_features, n)
    else:
        last = model.classifier[-1]
        model.classifier[-1] = nn.Linear(last.in_features, n)
    return model


def run_classification(spec: dict[str, Any]) -> dict[str, Any]:
    import numpy as np
    import torch
    from PIL import Image

    cfg = spec["config"]
    seed = int(cfg["seed"])
    torch.manual_seed(seed)
    train, val, classes = find_classification(spec["data_dir"], float(cfg["val_fraction"]), seed)
    dev = device()
    size = int(cfg["image_size"])
    hf = spec["source"] == "hf"
    if hf:
        from transformers import AutoImageProcessor, AutoModelForImageClassification

        processor = AutoImageProcessor.from_pretrained(spec["ref"])
        model = AutoModelForImageClassification.from_pretrained(
            spec["ref"], num_labels=len(classes), id2label=dict(enumerate(classes)),
            label2id={c: i for i, c in enumerate(classes)}, ignore_mismatched_sizes=True,
        )

        def prep(paths: list[str]) -> Any:
            ims = [Image.open(p).convert("RGB") for p in paths]
            return processor(images=ims, return_tensors="pt")["pixel_values"]
    else:
        model = _tv_classifier(spec, len(classes))
        mean = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
        std = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)

        def prep(paths: list[str]) -> Any:
            arr = [np.asarray(Image.open(p).convert("RGB").resize((size, size)), dtype="float32") / 255.0 for p in paths]
            x = torch.from_numpy(np.stack(arr)).permute(0, 3, 1, 2)
            return (x - mean) / std

    model.to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=float(cfg["learning_rate"]), weight_decay=0.01)
    bs, epochs = int(cfg["batch_size"]), int(cfg["epochs"])

    def forward(x: Any) -> Any:
        out = model(x.to(dev))
        return out.logits if hf else out

    def evaluate() -> tuple[float, float]:
        model.eval()
        preds: list[int] = []
        truth: list[int] = []
        with torch.no_grad():
            for b in batches(val, bs, False, seed):
                logits = forward(prep([p for p, _ in b]))
                preds += logits.argmax(1).cpu().tolist()
                truth += [y for _, y in b]
        acc = float(np.mean(np.asarray(preds) == np.asarray(truth)))
        f1s = []
        for c in range(len(classes)):
            tp = sum(1 for p, t in zip(preds, truth, strict=True) if p == c and t == c)
            fp = sum(1 for p, t in zip(preds, truth, strict=True) if p == c and t != c)
            fn = sum(1 for p, t in zip(preds, truth, strict=True) if p != c and t == c)
            f1s.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
        return acc, float(np.mean(f1s))

    history = []
    for ep in range(epochs):
        model.train()
        total, n = 0.0, 0
        for b in batches(train, bs, True, seed + ep):
            x = prep([p for p, _ in b])
            y = torch.tensor([t for _, t in b]).to(dev)
            loss = torch.nn.functional.cross_entropy(forward(x), y)
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += float(loss) * len(b)
            n += len(b)
        acc, f1 = evaluate()
        history.append({"epoch": ep + 1, "loss": total / max(n, 1), "val_accuracy": acc, "val_f1_macro": f1})
        emit(progress=history[-1], epochs=epochs)
    base = np.bincount([t for _, t in val], minlength=len(classes)).max() / len(val)
    out_dir = write_package(spec, model, classes, hf, processor if hf else None)
    return {"metrics": {"val_accuracy": history[-1]["val_accuracy"], "val_f1_macro": history[-1]["val_f1_macro"],
                        "majority_baseline": float(base)},
            "classes": classes, "train_images": len(train), "val_images": len(val), "history": history, "package": out_dir}


# ---------------------------------------------------------------- detection


def run_detection(spec: dict[str, Any]) -> dict[str, Any]:
    import torch
    from PIL import Image

    cfg = spec["config"]
    seed = int(cfg["seed"])
    torch.manual_seed(seed)
    train, val, classes = find_detection(spec["data_dir"], float(cfg["val_fraction"]), seed)
    dev = device()
    hf = spec["source"] == "hf"
    if hf:
        from transformers import AutoImageProcessor, AutoModelForObjectDetection

        processor = AutoImageProcessor.from_pretrained(spec["ref"])
        model = AutoModelForObjectDetection.from_pretrained(
            spec["ref"], num_labels=len(classes), id2label=dict(enumerate(classes)),
            label2id={c: i for i, c in enumerate(classes)}, ignore_mismatched_sizes=True,
        )

        def step(b: list[dict[str, Any]]) -> Any:
            ims = [Image.open(it["path"]).convert("RGB") for it in b]
            ann = [
                {"image_id": it["id"], "annotations": [
                    {"bbox": a["bbox"], "category_id": a["label"], "area": a["bbox"][2] * a["bbox"][3], "iscrowd": 0}
                    for a in it["boxes"]]}
                for it in b
            ]
            enc = processor(images=ims, annotations=ann, return_tensors="pt")
            kw = {"pixel_values": enc["pixel_values"].to(dev), "labels": [{k: v.to(dev) for k, v in t.items()} for t in enc["labels"]]}
            if "pixel_mask" in enc:
                kw["pixel_mask"] = enc["pixel_mask"].to(dev)
            return model(**kw).loss
    else:
        import torchvision
        from torchvision.models.detection.faster_rcnn import FastRCNNPredictor
        from torchvision.transforms.functional import to_tensor

        weights = None  # never torchvision pretrained weights (licence)
        model = getattr(torchvision.models.detection, spec["ref"])(weights=weights, weights_backbone=None)
        model.roi_heads.box_predictor = FastRCNNPredictor(model.roi_heads.box_predictor.cls_score.in_features, len(classes) + 1)

        def step(b: list[dict[str, Any]]) -> Any:
            imgs, targets = [], []
            for it in b:
                imgs.append(to_tensor(Image.open(it["path"]).convert("RGB")).to(dev))
                boxes = [[a["bbox"][0], a["bbox"][1], a["bbox"][0] + a["bbox"][2], a["bbox"][1] + a["bbox"][3]] for a in it["boxes"]]
                targets.append({"boxes": torch.tensor(boxes, dtype=torch.float32).to(dev),
                                "labels": torch.tensor([a["label"] + 1 for a in it["boxes"]], dtype=torch.int64).to(dev)})
            return sum(model(imgs, targets).values())

    model.to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=float(cfg["learning_rate"]), weight_decay=1e-4)
    bs, epochs = int(cfg["batch_size"]), int(cfg["epochs"])
    history = []
    for ep in range(epochs):
        model.train()
        total, n = 0.0, 0
        for b in batches(train, bs, True, seed + ep):
            loss = step(b)
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += float(loss) * len(b)
            n += len(b)
        val_total, vn = 0.0, 0
        with torch.no_grad():  # train mode on purpose: the detection losses are only returned there
            for b in batches(val, bs, False, seed):
                val_total += float(step(b)) * len(b)
                vn += len(b)
        history.append({"epoch": ep + 1, "loss": total / max(n, 1), "val_loss": val_total / max(vn, 1)})
        emit(progress=history[-1], epochs=epochs)
    out_dir = write_package(spec, model, classes, hf, processor if hf else None)
    return {"metrics": {"val_loss": history[-1]["val_loss"], "train_loss": history[-1]["loss"]},
            "classes": classes, "train_images": len(train), "val_images": len(val), "history": history, "package": out_dir}


# ----------------------------------------------------------------- package


def write_package(spec: dict[str, Any], model: Any, classes: list[str], hf: bool, processor: Any) -> str | None:
    """Save the model in the platform's package format; ``None`` when it cannot be packaged."""
    out = os.environ.get("MLFLOW_OUTPUT_DIR") or spec.get("output_dir") or "../output"
    os.makedirs(out, exist_ok=True)
    manifest: dict[str, Any] = {
        "format": "mymlflow-package/1", "gpu": False,
        "options": {"task": spec["task"], "classes": classes, "base_model": spec["ref"], "licence": spec.get("license")},
    }
    try:
        if hf:
            model.cpu().save_pretrained(os.path.join(out, "model"))
            processor.save_pretrained(os.path.join(out, "model"))
            manifest.update(flavor="transformers", files=["model"])
        else:
            import torch

            model.cpu().eval()
            torch.jit.script(model).save(os.path.join(out, "model.pt"))
            manifest.update(flavor="pytorch", files=["model.pt"])
            manifest["options"]["mode"] = "torchscript"
    except Exception as exc:  # noqa: BLE001 - training stands; only the package is missing
        emit(warning=f"package_not_written: {type(exc).__name__}")
        return None
    with open(os.path.join(out, MANIFEST), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh)
    return out


def classify_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__} {exc}".lower()
    if "out of memory" in text:
        return "vision_ft_oom"
    if "vision_dataset_invalid" in text:
        return "vision_dataset_invalid"
    if isinstance(exc, ImportError):
        return "vision_ft_dependency_missing"
    return "vision_ft_failed"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    spec = json.loads(ap.parse_args(argv).spec)
    started = time.time()
    missing = missing_dependencies(spec)
    if missing:
        emit(result={"error": "dependencies missing: " + ", ".join(missing), "error_code": "vision_ft_dependency_missing", "missing": missing})
        return 1
    try:
        result = (run_classification if spec["task"] == "classification" else run_detection)(spec)
        result["seconds"] = round(time.time() - started, 1)
        emit(result=result)
        return 0
    except Exception as exc:  # noqa: BLE001
        emit(result={"error": f"{type(exc).__name__}: {exc}"[:300], "error_code": classify_error(exc)})
        return 1


if __name__ == "__main__":
    sys.exit(main())
