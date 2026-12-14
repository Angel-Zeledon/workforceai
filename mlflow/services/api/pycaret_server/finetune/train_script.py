"""Runs ON THE COMPUTE AGENT: fine-tune a model and write ``out/result.json``.

    python -I -m pycaret_server.finetune.train_script --spec '<json>'

The spec is built by :func:`pycaret_server.finetune.spec.build_agent_job`. Progress goes to stdout as
``@@FT {json}`` lines (loss, eval loss, progress); the end state is ``out/result.json`` (metrics of the
base and of the tuned model on the SAME eval split, up to 20 sample answers, or an error code) plus the
weights in ``out/adapter`` (LoRA) or ``out/model`` (full). Heavy libraries are imported lazily:
torch (BSD-3), transformers, peft, datasets-free CSV reading, accelerate (Apache-2.0), bitsandbytes (MIT, QLoRA).
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import os
import sys
import time
from collections import Counter
from typing import Any

from pycaret_server.finetune import metrics
from pycaret_server.finetune.split import split_indices

PREFIX = "@@FT "
REQUIRED = {
    "classification": ("torch", "transformers"),
    "ner": ("torch", "transformers"),
    "llm_lora": ("torch", "transformers", "peft", "accelerate"),
    "llm_qlora": ("torch", "transformers", "peft", "accelerate", "bitsandbytes"),
}


class Failure(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def emit(**fields: Any) -> None:
    sys.stdout.write(PREFIX + json.dumps(fields, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def missing_dependencies(mode: str) -> list[str]:
    return [m for m in REQUIRED.get(mode, ()) if importlib.util.find_spec(m) is None]


def load_rows(path: str) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return [{k: (v or "") for k, v in r.items() if k is not None} for r in csv.DictReader(fh)]


def chat_text(system: str | None, prompt: str, response: str | None = None) -> str:
    """Plain template for tokenizers without a chat template."""
    out = (f"### System\n{system}\n\n" if system else "") + f"### User\n{prompt}\n\n### Assistant\n"
    return out + (response or "")


def majority_baseline(train_labels: list[str], eval_labels: list[str]) -> dict[str, float]:
    """What a model that always answers the most common label scores: the bar to beat."""
    top = Counter(train_labels).most_common(1)[0][0]
    pred = [top] * len(eval_labels)
    return {"accuracy": metrics.accuracy(eval_labels, pred), "macro_f1": metrics.macro_f1(eval_labels, pred)}


def write_result(out_dir: str, result: dict[str, Any]) -> None:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    # Also on stdout: when the script runs as a training job the server reads its log lines
    # (``seams.finetune_log_listener``), not the file. A log line keeps 4000 characters, so
    # only a few short text samples travel this way.
    slim = dict(result)
    slim["samples"] = [
        {k: str(v)[:120] for k, v in s.items()} for s in (result.get("samples") or [])[:5] if isinstance(s, dict)
    ]
    sys.stdout.write(PREFIX + json.dumps({"result": slim}, separators=(",", ":"), default=str) + "\n")
    sys.stdout.flush()


# ------------------------------------------------------------ classification


def _device() -> Any:
    import torch

    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _lr_schedule(opt: Any, total: int, warmup_ratio: float) -> Any:
    from transformers import get_linear_schedule_with_warmup

    return get_linear_schedule_with_warmup(opt, int(total * warmup_ratio), total)


def run_classification(spec: dict[str, Any], rows: list[dict[str, str]]) -> dict[str, Any]:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    cfg = spec["config"]
    tcol, lcol = cfg["text_column"], cfg["label_column"]
    rows = [r for r in rows if r.get(tcol, "").strip() and r.get(lcol, "").strip()]
    tr_i, ev_i = split_indices(len(rows), cfg["eval_fraction"], cfg["seed"])
    labels = sorted({r[lcol].strip() for r in rows})
    l2i = {lab: i for i, lab in enumerate(labels)}
    train, evals = [rows[i] for i in tr_i], [rows[i] for i in ev_i]
    base = majority_baseline([r[lcol].strip() for r in train], [r[lcol].strip() for r in evals])
    torch.manual_seed(cfg["seed"])
    tok = AutoTokenizer.from_pretrained(spec["base_model"].split("@")[0])
    model = AutoModelForSequenceClassification.from_pretrained(
        spec["base_model"].split("@")[0], num_labels=len(labels),
        id2label=dict(enumerate(labels)), label2id=l2i,
    ).to(_device())
    dev = _device()

    def batches(data: list[dict[str, str]], size: int, shuffle: bool, rnd: int):
        idx = list(range(len(data)))
        if shuffle:
            import random

            random.Random(rnd).shuffle(idx)
        for s in range(0, len(idx), size):
            chunk = [data[i] for i in idx[s : s + size]]
            enc = tok([r[tcol] for r in chunk], truncation=True, max_length=cfg["max_length"], padding=True,
                      return_tensors="pt").to(dev)
            yield enc, torch.tensor([l2i[r[lcol].strip()] for r in chunk]).to(dev)

    steps_per_epoch = max(1, math.ceil(len(train) / cfg["batch_size"]))
    total = steps_per_epoch * cfg["epochs"]
    opt = torch.optim.AdamW(model.parameters(), lr=cfg["learning_rate"], weight_decay=cfg["weight_decay"])
    sched = _lr_schedule(opt, total, cfg["warmup_ratio"])
    step = 0
    for epoch in range(cfg["epochs"]):
        model.train()
        for enc, y in batches(train, cfg["batch_size"], True, cfg["seed"] + epoch):
            loss = model(**enc, labels=y).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            step += 1
            if step % 5 == 0 or step == total:
                emit(step=step, epoch=step / steps_per_epoch, loss=float(loss),
                     lr=sched.get_last_lr()[0], progress=step / total)
    model.eval()
    preds: list[str] = []
    ev_loss = 0.0
    with torch.no_grad():
        for enc, y in batches(evals, cfg["batch_size"], False, 0):
            out = model(**enc, labels=y)
            ev_loss += float(out.loss) * len(y)
            preds += [labels[i] for i in out.logits.argmax(-1).tolist()]
    truth = [r[lcol].strip() for r in evals]
    tuned = {"accuracy": metrics.accuracy(truth, preds), "macro_f1": metrics.macro_f1(truth, preds),
             "eval_loss": ev_loss / max(1, len(evals))}
    emit(step=total, eval_loss=tuned["eval_loss"], accuracy=tuned["accuracy"], macro_f1=tuned["macro_f1"])
    out_dir = os.path.join(spec["output_dir"], "model")
    model.save_pretrained(out_dir)
    tok.save_pretrained(out_dir)
    samples = [{"input": r[tcol], "expected": r[lcol], "base": max(Counter(
        r2[lcol].strip() for r2 in train).items(), key=lambda kv: kv[1])[0], "tuned": p}
        for r, p in list(zip(evals, preds, strict=False))[:20]]
    return {"base_metrics": {k: v for k, v in base.items()}, "tuned_metrics": tuned, "samples": samples,
            "base_kind": "majority_class", "labels": labels}


# ------------------------------------------------------------------- NER


def run_ner(spec: dict[str, Any], rows: list[dict[str, str]]) -> dict[str, Any]:
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    cfg = spec["config"]
    kc, gc = cfg["tokens_column"], cfg["tags_column"]
    rows = [r for r in rows if r.get(kc, "").strip() and len(r[kc].split()) == len(r.get(gc, "").split())]
    tr_i, ev_i = split_indices(len(rows), cfg["eval_fraction"], cfg["seed"])
    tags = sorted({t for r in rows for t in r[gc].split()} | {"O"})
    t2i = {t: i for i, t in enumerate(tags)}
    train, evals = [rows[i] for i in tr_i], [rows[i] for i in ev_i]
    truth = [r[gc].split() for r in evals]
    base = metrics.entity_f1(truth, [["O"] * len(t) for t in truth])  # a model that tags nothing
    base_m = {"f1": base["f1"], "precision": base["precision"], "recall": base["recall"]}
    name = spec["base_model"].split("@")[0]
    tok = AutoTokenizer.from_pretrained(name, add_prefix_space=True) if "roberta" in name else AutoTokenizer.from_pretrained(name)
    dev = _device()
    model = AutoModelForTokenClassification.from_pretrained(
        name, num_labels=len(tags), id2label=dict(enumerate(tags)), label2id=t2i, ignore_mismatched_sizes=True
    ).to(dev)

    def encode(chunk: list[dict[str, str]]):
        words = [r[kc].split() for r in chunk]
        enc = tok(words, is_split_into_words=True, truncation=True, max_length=cfg["max_length"], padding=True,
                  return_tensors="pt")
        labs = []
        for b, r in enumerate(chunk):
            prev = None
            row = []
            for w in enc.word_ids(batch_index=b):
                row.append(-100 if w is None or w == prev else t2i[r[gc].split()[w]])
                prev = w
            labs.append(row)
        return enc.to(dev), torch.tensor(labs).to(dev), [enc.word_ids(batch_index=b) for b in range(len(chunk))]

    import random

    steps_per_epoch = max(1, math.ceil(len(train) / cfg["batch_size"]))
    total = steps_per_epoch * cfg["epochs"]
    opt = torch.optim.AdamW(model.parameters(), lr=cfg["learning_rate"], weight_decay=cfg["weight_decay"])
    sched = _lr_schedule(opt, total, cfg["warmup_ratio"])
    step = 0
    for epoch in range(cfg["epochs"]):
        model.train()
        order = list(range(len(train)))
        random.Random(cfg["seed"] + epoch).shuffle(order)
        for s in range(0, len(order), cfg["batch_size"]):
            enc, labs, _ = encode([train[i] for i in order[s : s + cfg["batch_size"]]])
            loss = model(**enc, labels=labs).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            step += 1
            if step % 5 == 0 or step == total:
                emit(step=step, loss=float(loss), lr=sched.get_last_lr()[0], progress=step / total)
    model.eval()
    preds: list[list[str]] = []
    with torch.no_grad():
        for s in range(0, len(evals), cfg["batch_size"]):
            chunk = evals[s : s + cfg["batch_size"]]
            enc, _labs, wids = encode(chunk)
            pred_ids = model(**enc).logits.argmax(-1).tolist()
            for b, r in enumerate(chunk):
                out = ["O"] * len(r[kc].split())
                seen: set[int] = set()
                for pos, w in enumerate(wids[b]):
                    if w is not None and w not in seen:
                        seen.add(w)
                        out[w] = tags[pred_ids[b][pos]]
                preds.append(out)
    res = metrics.entity_f1(truth, preds)
    tuned = {"f1": res["f1"], "precision": res["precision"], "recall": res["recall"]}
    emit(step=total, f1=tuned["f1"])
    out_dir = os.path.join(spec["output_dir"], "model")
    model.save_pretrained(out_dir)
    tok.save_pretrained(out_dir)
    samples = [{"input": r[kc], "expected": r[gc], "base": " ".join(["O"] * len(r[gc].split())),
                "tuned": " ".join(p)} for r, p in list(zip(evals, preds, strict=False))[:20]]
    return {"base_metrics": base_m, "tuned_metrics": tuned, "samples": samples, "base_kind": "all_outside",
            "labels": tags}


# -------------------------------------------------------------------- LLM


def run_llm(spec: dict[str, Any], rows: list[dict[str, str]]) -> dict[str, Any]:
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    cfg = spec["config"]
    pc, rc, sysmsg = cfg["prompt_column"], cfg["response_column"], cfg.get("system_prompt")
    rows = [r for r in rows if r.get(pc, "").strip() and r.get(rc, "").strip()]
    tr_i, ev_i = split_indices(len(rows), cfg["eval_fraction"], cfg["seed"])
    train, evals = [rows[i] for i in tr_i], [rows[i] for i in ev_i]
    name = spec["base_model"].split("@")[0]
    tok = AutoTokenizer.from_pretrained(name)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    kw: dict[str, Any] = {"torch_dtype": torch.bfloat16 if torch.cuda.is_available() else torch.float32}
    if spec["mode"] == "llm_qlora":
        from transformers import BitsAndBytesConfig

        kw["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16)
        kw["device_map"] = {"": 0}
    model = AutoModelForCausalLM.from_pretrained(name, **kw)
    if spec["mode"] == "llm_qlora":
        from peft import prepare_model_for_kbit_training

        model = prepare_model_for_kbit_training(model)
    elif torch.cuda.is_available():
        model = model.to("cuda")
    model = get_peft_model(model, LoraConfig(
        r=cfg["lora_r"], lora_alpha=cfg["lora_alpha"], lora_dropout=cfg["lora_dropout"],
        target_modules=cfg["target_modules"] if cfg["target_modules"] != ["all-linear"] else "all-linear",
        task_type="CAUSAL_LM"))
    dev = next(model.parameters()).device

    def prompt_ids(r: dict[str, str]) -> list[int]:
        msgs = ([{"role": "system", "content": sysmsg}] if sysmsg else []) + [{"role": "user", "content": r[pc]}]
        if getattr(tok, "chat_template", None):
            return tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=True)
        return tok(chat_text(sysmsg, r[pc]))["input_ids"]

    def example(r: dict[str, str]) -> tuple[list[int], list[int]]:
        p = prompt_ids(r)
        a = tok(r[rc] + (tok.eos_token or ""), add_special_tokens=False)["input_ids"]
        ids = (p + a)[: cfg["max_length"]]
        labels = ([-100] * len(p) + a)[: cfg["max_length"]]
        return ids, labels

    def collate(chunk: list[dict[str, str]]):
        ex = [example(r) for r in chunk]
        n = max(len(i) for i, _ in ex)
        ids = torch.tensor([i + [tok.pad_token_id] * (n - len(i)) for i, _ in ex]).to(dev)
        lab = torch.tensor([lb + [-100] * (n - len(lb)) for _, lb in ex]).to(dev)
        att = torch.tensor([[1] * len(i) + [0] * (n - len(i)) for i, _ in ex]).to(dev)
        return ids, lab, att

    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=cfg["learning_rate"], weight_decay=cfg["weight_decay"])
    micro = max(1, math.ceil(len(train) / cfg["batch_size"]))
    total = max(1, (micro // cfg["grad_accum"]) * cfg["epochs"])
    sched = _lr_schedule(opt, total, cfg["warmup_ratio"])
    import random

    step = 0
    for epoch in range(cfg["epochs"]):
        model.train()
        order = list(range(len(train)))
        random.Random(cfg["seed"] + epoch).shuffle(order)
        acc = 0
        for s in range(0, len(order), cfg["batch_size"]):
            ids, lab, att = collate([train[i] for i in order[s : s + cfg["batch_size"]]])
            loss = model(input_ids=ids, attention_mask=att, labels=lab).loss / cfg["grad_accum"]
            loss.backward()
            acc += 1
            if acc % cfg["grad_accum"] == 0:
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step()
                sched.step()
                opt.zero_grad()
                step += 1
                emit(step=step, epoch=float(epoch), loss=float(loss) * cfg["grad_accum"],
                     lr=sched.get_last_lr()[0], progress=min(1.0, step / total))
    model.eval()

    def eval_loss() -> float:
        tot, n = 0.0, 0
        with torch.no_grad():
            for s in range(0, len(evals), cfg["batch_size"]):
                ids, lab, att = collate(evals[s : s + cfg["batch_size"]])
                out = model(input_ids=ids, attention_mask=att, labels=lab)
                tot += float(out.loss) * len(ids)
                n += len(ids)
        return tot / max(1, n)

    def generate(r: dict[str, str]) -> str:
        ids = torch.tensor([prompt_ids(r)[-cfg["max_length"]:]]).to(dev)
        with torch.no_grad():
            out = model.generate(input_ids=ids, max_new_tokens=128, do_sample=False,
                                 pad_token_id=tok.pad_token_id)
        return tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True).strip()

    sample_rows = evals[:50]
    refs = [r[rc] for r in sample_rows]
    tuned_loss = eval_loss()
    tuned_out = [generate(r) for r in sample_rows]
    with model.disable_adapter():  # the same weights without the adapter = the base model
        base_loss = eval_loss()
        base_out = [generate(r) for r in sample_rows]

    def pack(loss: float, outs: list[str]) -> dict[str, float]:
        return {"eval_loss": loss, "perplexity": metrics.perplexity(loss),
                "exact_match": metrics.exact_match(refs, outs), "token_f1": metrics.mean_token_f1(refs, outs)}

    tuned, base = pack(tuned_loss, tuned_out), pack(base_loss, base_out)
    emit(step=step, eval_loss=tuned_loss)
    model.save_pretrained(os.path.join(spec["output_dir"], "adapter"))
    tok.save_pretrained(os.path.join(spec["output_dir"], "adapter"))
    samples = [{"input": r[pc], "expected": r[rc], "base": b, "tuned": t}
               for r, b, t in list(zip(sample_rows, base_out, tuned_out, strict=False))[:20]]
    return {"base_metrics": base, "tuned_metrics": tuned, "samples": samples, "base_kind": "base_model"}


# ------------------------------------------------------------------- main

RUNNERS = {"classification": run_classification, "ner": run_ner, "llm_lora": run_llm, "llm_qlora": run_llm}


def classify_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__} {exc}".lower()
    if "out of memory" in text or "cuda oom" in text:
        return "finetune_out_of_memory"
    if any(w in text for w in ("connection", "401", "403", "gated", "repository not found", "offline")):
        return "finetune_model_download_failed"
    return "finetune_training_failed"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    spec = json.loads(ap.parse_args(argv).spec)
    out_dir = spec.get("output_dir", "out")
    started = time.time()
    try:
        miss = missing_dependencies(spec["mode"])
        if miss:
            raise Failure("finetune_dependency_missing", "missing on this machine: " + ", ".join(miss))
        rows = load_rows(spec["data_file"])
        if not rows:
            raise Failure("finetune_data_invalid", "the data file is empty")
        result = RUNNERS[spec["mode"]](spec, rows)
        result["seconds"] = round(time.time() - started, 1)
        write_result(out_dir, result)
        return 0
    except Failure as exc:
        write_result(out_dir, {"error": str(exc), "error_code": exc.code})
    except Exception as exc:  # noqa: BLE001 - reported, never raised past the agent
        write_result(out_dir, {"error": f"{type(exc).__name__}: {exc}"[:300], "error_code": classify_error(exc)})
    return 1


if __name__ == "__main__":
    sys.exit(main())
