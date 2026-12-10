"""Base models for vision fine-tuning, and what each one's licence allows.

Every entry was checked on ``CHECKED_AT`` from the model card (Hugging Face) or the project licence
(torchvision). Findings that matter:

* Hugging Face entries below declare ``apache-2.0`` in their card metadata (checked 2026-12-09);
  ``commercial_use`` is ``yes``.
* torchvision's *code* is BSD-3-Clause. Its *pre-trained weights* carry no licence of their own: the
  torchvision documentation says they "may have their own licenses or terms and conditions derived from
  the dataset used for training" (ImageNet-1k, COCO) and leaves the check to the user. So pre-trained
  torchvision weights are listed with ``commercial_use: "conditions"`` and are used only when the
  request says ``accept_weights_terms: true``. The torchvision architectures with random weights
  (``weights: "scratch"``) carry no such terms.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

CHECKED_AT = "2026-12-09"
TASKS = ("classification", "detection")
COMMERCIAL = ("yes", "conditions")
_APACHE = "https://www.apache.org/licenses/LICENSE-2.0"
_BSD3 = "https://opensource.org/license/bsd-3-clause"
_TV_NOTE = (
    "torchvision publishes no licence for these weights; the training data's terms may apply. "
    "Use them only if you have checked that they allow your use."
)


@dataclass(frozen=True)
class VisionModel:
    slug: str
    task: str
    source: str  # hf | torchvision
    ref: str  # Hugging Face id, or torchvision builder name
    name: str
    params_m: float
    weights: str  # pretrained | scratch
    license: str  # licence of the code / model card
    license_url: str
    weights_license: str  # licence of the weights, or why there is none
    commercial_use: str
    requires_ack: bool = False
    vram_gb: float = 4.0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["license_checked_at"] = CHECKED_AT
        d["source_url"] = (
            f"https://huggingface.co/{self.ref}" if self.source == "hf" else "https://github.com/pytorch/vision"
        )
        return d


def _hf(slug: str, task: str, ref: str, name: str, params: float, vram: float, note: str = "") -> VisionModel:
    return VisionModel(slug, task, "hf", ref, name, params, "pretrained", "apache-2.0", _APACHE, "apache-2.0", "yes",
                       False, vram, note)


def _scratch(slug: str, task: str, ref: str, name: str, params: float, vram: float) -> VisionModel:
    return VisionModel(slug, task, "torchvision", ref, name, params, "scratch", "BSD-3-Clause", _BSD3,
                       "none (random initial weights)", "yes", False, vram, "Trains from random weights: needs more data and epochs.")


def _tv(slug: str, task: str, ref: str, name: str, params: float, vram: float) -> VisionModel:
    return VisionModel(slug, task, "torchvision", ref, name, params, "pretrained", "BSD-3-Clause", _BSD3,
                       "unspecified; training-data terms may apply", "conditions", True, vram, _TV_NOTE)


CATALOG: tuple[VisionModel, ...] = (
    _hf("cls-resnet50-hf", "classification", "microsoft/resnet-50", "ResNet-50 (Microsoft)", 25.6, 4.0,
        "Trained on ImageNet-1k. A solid default."),
    _hf("cls-dinov2-small", "classification", "facebook/dinov2-small", "DINOv2 small", 22.0, 4.0,
        "Strong features with few labelled images."),
    _scratch("cls-resnet18-scratch", "classification", "resnet18", "ResNet-18 (random weights)", 11.7, 2.0),
    _scratch("cls-mobilenetv3-scratch", "classification", "mobilenet_v3_large", "MobileNetV3 large (random weights)", 5.4, 2.0),
    _tv("cls-resnet50-tv", "classification", "resnet50", "ResNet-50 (torchvision weights)", 25.6, 4.0),
    _tv("cls-mobilenetv3-tv", "classification", "mobilenet_v3_large", "MobileNetV3 large (torchvision weights)", 5.4, 2.0),
    _hf("det-yolos-tiny", "detection", "hustvl/yolos-tiny", "YOLOS tiny", 6.5, 6.0, "Small and quick to fine-tune."),
    _hf("det-detr-resnet50", "detection", "facebook/detr-resnet-50", "DETR ResNet-50", 41.0, 12.0,
        "Accurate; needs more epochs and memory."),
    _scratch("det-fasterrcnn-mobilenet-scratch", "detection", "fasterrcnn_mobilenet_v3_large_fpn",
             "Faster R-CNN MobileNetV3 (random weights)", 19.4, 6.0),
    _tv("det-fasterrcnn-mobilenet-tv", "detection", "fasterrcnn_mobilenet_v3_large_fpn",
        "Faster R-CNN MobileNetV3 (torchvision COCO weights)", 19.4, 6.0),
)
BY_SLUG = {m.slug: m for m in CATALOG}


def models(task: str | None = None) -> list[VisionModel]:
    return [m for m in CATALOG if task in (None, m.task)]


def get(slug: str) -> VisionModel | None:
    return BY_SLUG.get(slug)
