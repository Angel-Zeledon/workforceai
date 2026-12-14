"""Curated catalog of open models: source, size, license, tasks and hardware needs.

The list is written by hand from each model card (``CATALOG_CHECKED_AT``). Licenses
matter: ``commercial_use`` is ``yes`` (permissive, e.g. Apache-2.0 / MIT), ``conditions``
(a custom license that allows commercial use with terms the user must read) or ``no``
(non-commercial). Custom Hub ids are looked up live by :mod:`pycaret_server.finetune.hub`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

CATALOG_CHECKED_AT = "2026-12-01"
KINDS = ("classifier", "ner", "embedding", "llm", "vision")
COMMERCIAL = ("yes", "conditions", "no")

_APACHE = "https://www.apache.org/licenses/LICENSE-2.0"
_MIT = "https://opensource.org/license/mit"


@dataclass(frozen=True)
class FoundationModel:
    slug: str
    hub_id: str
    name: str
    kind: str
    params_m: int  # millions of parameters
    size_gb: float  # weights download, half precision where the repo ships it
    license: str
    license_url: str
    commercial_use: str
    gated: bool
    tasks: tuple[str, ...]
    languages: tuple[str, ...] = ("en",)
    context: int | None = None
    # VRAM (GB) needed to run it, and to fine-tune it by each method that fits.
    vram_infer_gb: float = 2.0
    vram_finetune_gb: dict[str, float] = field(default_factory=dict)
    finetune_modes: tuple[str, ...] = ()
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tasks"] = list(self.tasks)
        d["languages"] = list(self.languages)
        d["finetune_modes"] = list(self.finetune_modes)
        d["non_commercial"] = self.commercial_use == "no"
        d["source_url"] = f"https://huggingface.co/{self.hub_id}"
        d["license_checked_at"] = CATALOG_CHECKED_AT
        return d


def _m(*a: Any, **k: Any) -> FoundationModel:
    return FoundationModel(*a, **k)


_LLAMA_32 = "https://www.llama.com/llama3_2/license/"
_LLAMA_31 = "https://www.llama.com/llama3_1/license/"
_GEMMA = "https://ai.google.dev/gemma/terms"

CATALOG: tuple[FoundationModel, ...] = (
    # ---- text classification bases (full fine-tune)
    _m("distilbert-base-uncased", "distilbert/distilbert-base-uncased", "DistilBERT base (uncased)", "classifier",
       66, 0.27, "apache-2.0", _APACHE, "yes", False, ("text-classification", "ner"), ("en",), 512, 1.0,
       {"full": 4.0}, ("classification", "ner"), "Small and fast; a good first model for English text."),
    _m("bert-base-multilingual-cased", "google-bert/bert-base-multilingual-cased", "BERT base multilingual",
       "classifier", 179, 0.71, "apache-2.0", _APACHE, "yes", False, ("text-classification", "ner"),
       ("multilingual",), 512, 1.5, {"full": 6.0}, ("classification", "ner")),
    _m("xlm-roberta-base", "FacebookAI/xlm-roberta-base", "XLM-RoBERTa base", "classifier", 278, 1.1, "mit", _MIT,
       "yes", False, ("text-classification", "ner"), ("multilingual",), 512, 2.0, {"full": 8.0},
       ("classification", "ner"), "Strong multilingual encoder (about 100 languages, Spanish included)."),
    _m("deberta-v3-base", "microsoft/deberta-v3-base", "DeBERTa v3 base", "classifier", 184, 0.74, "mit", _MIT,
       "yes", False, ("text-classification", "ner"), ("en",), 512, 2.0, {"full": 8.0}, ("classification", "ner"),
       "Often the most accurate base-size English encoder."),
    _m("roberta-base", "FacebookAI/roberta-base", "RoBERTa base", "classifier", 125, 0.5, "mit", _MIT, "yes", False,
       ("text-classification", "ner"), ("en",), 512, 1.5, {"full": 6.0}, ("classification", "ner")),
    _m("electra-base-discriminator", "google/electra-base-discriminator", "ELECTRA base", "classifier", 110, 0.44,
       "apache-2.0", _APACHE, "yes", False, ("text-classification",), ("en",), 512, 1.5, {"full": 6.0},
       ("classification", "ner")),
    _m("bert-base-ner", "dslim/bert-base-NER", "BERT base NER (people, places, organizations)", "ner", 108, 0.43,
       "mit", _MIT, "yes", False, ("ner",), ("en",), 512, 1.5, {"full": 6.0}, ("ner",),
       "Already tuned for named entities; continue from it with your own labels."),
    # ---- embeddings
    _m("all-minilm-l6-v2", "sentence-transformers/all-MiniLM-L6-v2", "all-MiniLM-L6-v2", "embedding", 23, 0.09,
       "apache-2.0", _APACHE, "yes", False, ("embeddings", "similarity"), ("en",), 256, 0.5),
    _m("bge-small-en", "BAAI/bge-small-en-v1.5", "BGE small (English)", "embedding", 33, 0.13, "mit", _MIT, "yes",
       False, ("embeddings", "retrieval"), ("en",), 512, 0.5),
    _m("bge-m3", "BAAI/bge-m3", "BGE-M3 (multilingual)", "embedding", 568, 2.3, "mit", _MIT, "yes", False,
       ("embeddings", "retrieval"), ("multilingual",), 8192, 3.0, note="Dense, sparse and multi-vector retrieval."),
    _m("multilingual-e5-small", "intfloat/multilingual-e5-small", "multilingual-e5-small", "embedding", 118, 0.47,
       "mit", _MIT, "yes", False, ("embeddings", "retrieval"), ("multilingual",), 512, 1.0),
    # ---- LLMs
    _m("smollm2-1.7b-instruct", "HuggingFaceTB/SmolLM2-1.7B-Instruct", "SmolLM2 1.7B Instruct", "llm", 1700, 3.4,
       "apache-2.0", _APACHE, "yes", False, ("chat", "instruction", "text-generation"), ("en",), 8192, 4.0,
       {"lora": 8.0, "qlora": 5.0}, ("llm_lora", "llm_qlora")),
    _m("tinyllama-1.1b-chat", "TinyLlama/TinyLlama-1.1B-Chat-v1.0", "TinyLlama 1.1B Chat", "llm", 1100, 2.2,
       "apache-2.0", _APACHE, "yes", False, ("chat", "text-generation"), ("en",), 2048, 3.0,
       {"lora": 6.0, "qlora": 4.0}, ("llm_lora", "llm_qlora")),
    _m("qwen2.5-0.5b-instruct", "Qwen/Qwen2.5-0.5B-Instruct", "Qwen2.5 0.5B Instruct", "llm", 500, 1.0,
       "apache-2.0", _APACHE, "yes", False, ("chat", "instruction", "text-generation"), ("multilingual",), 32768,
       2.0, {"lora": 5.0, "qlora": 3.0}, ("llm_lora", "llm_qlora")),
    _m("qwen2.5-1.5b-instruct", "Qwen/Qwen2.5-1.5B-Instruct", "Qwen2.5 1.5B Instruct", "llm", 1500, 3.1,
       "apache-2.0", _APACHE, "yes", False, ("chat", "instruction", "text-generation"), ("multilingual",), 32768,
       4.0, {"lora": 8.0, "qlora": 5.0}, ("llm_lora", "llm_qlora")),
    _m("qwen2.5-3b-instruct", "Qwen/Qwen2.5-3B-Instruct", "Qwen2.5 3B Instruct", "llm", 3000, 6.2,
       "qwen-research", "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct/blob/main/LICENSE", "no", False,
       ("chat", "instruction", "text-generation"), ("multilingual",), 32768, 8.0, {"lora": 14.0, "qlora": 8.0},
       ("llm_lora", "llm_qlora"), "Research license: NOT for commercial use. Pick the 1.5B or 7B (Apache-2.0)."),
    _m("qwen2.5-7b-instruct", "Qwen/Qwen2.5-7B-Instruct", "Qwen2.5 7B Instruct", "llm", 7600, 15.2, "apache-2.0",
       _APACHE, "yes", False, ("chat", "instruction", "text-generation"), ("multilingual",), 131072, 16.0,
       {"lora": 24.0, "qlora": 10.0}, ("llm_lora", "llm_qlora")),
    _m("phi-3.5-mini-instruct", "microsoft/Phi-3.5-mini-instruct", "Phi-3.5 mini Instruct", "llm", 3800, 7.6,
       "mit", _MIT, "yes", False, ("chat", "instruction", "text-generation"), ("en",), 131072, 8.0,
       {"lora": 16.0, "qlora": 8.0}, ("llm_lora", "llm_qlora")),
    _m("mistral-7b-instruct-v0.3", "mistralai/Mistral-7B-Instruct-v0.3", "Mistral 7B Instruct v0.3", "llm", 7250,
       14.5, "apache-2.0", _APACHE, "yes", True, ("chat", "instruction", "text-generation"), ("en",), 32768, 16.0,
       {"lora": 24.0, "qlora": 10.0}, ("llm_lora", "llm_qlora"),
       "Access request on the Hub (a token with access is needed on the agent)."),
    _m("llama-3.2-1b-instruct", "meta-llama/Llama-3.2-1B-Instruct", "Llama 3.2 1B Instruct", "llm", 1240, 2.5,
       "llama3.2", _LLAMA_32, "conditions", True, ("chat", "instruction", "text-generation"), ("multilingual",),
       131072, 4.0, {"lora": 8.0, "qlora": 5.0}, ("llm_lora", "llm_qlora"),
       "Llama community license: attribution, acceptable-use policy and a 700M monthly-user limit."),
    _m("llama-3.2-3b-instruct", "meta-llama/Llama-3.2-3B-Instruct", "Llama 3.2 3B Instruct", "llm", 3210, 6.4,
       "llama3.2", _LLAMA_32, "conditions", True, ("chat", "instruction", "text-generation"), ("multilingual",),
       131072, 8.0, {"lora": 14.0, "qlora": 8.0}, ("llm_lora", "llm_qlora"),
       "Llama community license: attribution, acceptable-use policy and a 700M monthly-user limit."),
    _m("llama-3.1-8b-instruct", "meta-llama/Llama-3.1-8B-Instruct", "Llama 3.1 8B Instruct", "llm", 8030, 16.1,
       "llama3.1", _LLAMA_31, "conditions", True, ("chat", "instruction", "text-generation"), ("multilingual",),
       131072, 18.0, {"lora": 26.0, "qlora": 11.0}, ("llm_lora", "llm_qlora"),
       "Llama community license: attribution, acceptable-use policy and a 700M monthly-user limit."),
    _m("gemma-2-2b-it", "google/gemma-2-2b-it", "Gemma 2 2B Instruct", "llm", 2610, 5.2, "gemma", _GEMMA,
       "conditions", True, ("chat", "instruction", "text-generation"), ("en",), 8192, 6.0,
       {"lora": 12.0, "qlora": 7.0}, ("llm_lora", "llm_qlora"), "Gemma terms of use with a prohibited-use policy."),
    _m("command-r7b", "CohereLabs/c4ai-command-r7b-12-2024", "Command R7B", "llm", 7000, 15.0, "cc-by-nc-4.0",
       "https://creativecommons.org/licenses/by-nc/4.0/", "no", True, ("chat", "instruction", "rag"),
       ("multilingual",), 131072, 16.0, {"lora": 24.0, "qlora": 10.0}, ("llm_lora", "llm_qlora"),
       "Non-commercial license (CC-BY-NC): research and personal use only."),
    # ---- vision (catalog and import only)
    _m("vit-base-patch16-224", "google/vit-base-patch16-224", "ViT base", "vision", 86, 0.35, "apache-2.0", _APACHE,
       "yes", False, ("image-classification",), ("n/a",), None, 1.5),
    _m("dinov2-small", "facebook/dinov2-small", "DINOv2 small", "vision", 22, 0.09, "apache-2.0", _APACHE, "yes",
       False, ("image-features", "embeddings"), ("n/a",), None, 1.0),
    _m("clip-vit-base-patch32", "openai/clip-vit-base-patch32", "CLIP ViT-B/32", "vision", 151, 0.6, "mit", _MIT,
       "yes", False, ("zero-shot-image-classification", "embeddings"), ("en",), 77, 1.5),
    _m("resnet-50", "microsoft/resnet-50", "ResNet-50", "vision", 26, 0.1, "apache-2.0", _APACHE, "yes", False,
       ("image-classification",), ("n/a",), None, 1.0),
)

_BY_SLUG = {m.slug: m for m in CATALOG}
assert len(_BY_SLUG) == len(CATALOG)


def get(slug: str) -> FoundationModel | None:
    return _BY_SLUG.get(slug)


def by_hub_id(hub_id: str) -> FoundationModel | None:
    low = hub_id.lower()
    return next((m for m in CATALOG if m.hub_id.lower() == low), None)


def search(
    *,
    kind: str | None = None,
    task: str | None = None,
    q: str | None = None,
    commercial_only: bool = False,
    max_vram_gb: float | None = None,
    finetunable: bool = False,
) -> list[FoundationModel]:
    out: list[FoundationModel] = []
    needle = (q or "").strip().lower()
    for m in CATALOG:
        if kind and m.kind != kind:
            continue
        if task and task not in m.tasks:
            continue
        if commercial_only and m.commercial_use == "no":
            continue
        if finetunable and not m.finetune_modes:
            continue
        if max_vram_gb is not None and m.vram_infer_gb > max_vram_gb:
            continue
        if needle and needle not in f"{m.name} {m.hub_id} {m.license} {' '.join(m.tasks)}".lower():
            continue
        out.append(m)
    return out
