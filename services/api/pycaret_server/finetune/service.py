"""Create, run, track, register and compare fine-tuning jobs."""

from __future__ import annotations

import csv
import io
import math
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.billing import account_limits
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    RegisteredModel,
    RegisteredModelVersion,
)
from pycaret_server.errors import ApiError
from pycaret_server.finetune import catalog, hosted, hub, metrics, spec, submit
from pycaret_server.finetune.models import FinetuneJob
from pycaret_server.finetune.split import split_indices

ACTIVE = ("queued", "running")
TERMINAL = ("succeeded", "failed", "cancelled")
_NAME_OK = re.compile(r"^[\w .:/()+-]{1,80}$")


# ------------------------------------------------------------------ gates


def require_enabled() -> None:
    if not get_settings().finetune_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "finetune_disabled", "fine-tuning is not enabled on this server"
        )


def block_demo(user: Any) -> None:
    if demo.is_demo(user):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "finetune_demo_blocked", "demo accounts cannot fine-tune models"
        )


def limits_view(db: Session, workspace_id: str) -> dict[str, Any]:
    from pycaret_server.billing import plans

    s = get_settings()
    _plan, lim = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    cap = None if lim is None else lim.max_finetune_jobs_per_month
    return {
        "enabled": s.finetune_enabled,
        "jobs_this_month": account_limits.finetune_jobs_this_month(db, workspace_id),
        "max_jobs_per_month": cap,
        "max_rows": s.finetune_max_rows,
        "min_rows": s.finetune_min_rows,
        "max_active": s.finetune_max_active_per_workspace,
        "modes": list(spec.MODES),
        "hyperparameters": {k: {"default": v[0], "min": v[1], "max": v[2]} for k, v in spec.HYPER.items()},
        "llm_defaults": spec.LLM_DEFAULTS,
        "lora_targets": sorted(spec.LORA_TARGETS),
        "dependencies": ["torch", "transformers", "peft", "datasets", "accelerate", "bitsandbytes (QLoRA)"],
    }


# ---------------------------------------------------------------- license


def license_facts(info: dict[str, Any]) -> dict[str, Any]:
    return {k: info.get(k) for k in ("license", "license_url", "commercial_use", "gated", "hub_id")}


def require_license_ack(info: dict[str, Any], ack: bool) -> None:
    """A non-commercial license must be acknowledged by the user."""
    if info.get("commercial_use") == "no" and not ack:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_license_ack_required",
            "this model has a non-commercial license: confirm you have read it to continue",
            license=str(info.get("license"))[:64],
            hub_id=str(info.get("hub_id"))[:120],
        )


def resolve_model(ref: str, *, ack: bool) -> tuple[dict[str, Any], catalog.FoundationModel | None]:
    """Catalog slug or Hub id -> license facts. Hub ids outside the catalog are looked up live."""
    m = catalog.get(ref) or catalog.by_hub_id(ref)
    if m is not None:
        info = {
            "hub_id": m.hub_id,
            "license": m.license,
            "license_url": m.license_url,
            "commercial_use": m.commercial_use,
            "gated": m.gated,
            "revision": None,
        }
        require_license_ack(info, ack)
        return info, m
    facts = hub.lookup(ref)
    info = {**facts, "license_url": f"https://huggingface.co/{ref}"}
    require_license_ack(info, ack)
    return info, None


# ------------------------------------------------------------------- data


def source_rows(db: Session, ds: DataSource) -> tuple[list[str], list[dict[str, str]]]:
    """Header and rows (as strings) of a CSV-like data source, capped by the job row limit."""
    from pycaret_server.api.ask_data import _source_blob

    blob = _source_blob(ds, db)
    cap = get_settings().finetune_max_rows
    try:
        reader = csv.DictReader(io.StringIO(blob.decode("utf-8-sig", errors="replace"), newline=""))
        columns = [str(c) for c in (reader.fieldnames or [])]
        rows: list[dict[str, str]] = []
        for r in reader:
            rows.append({k: ("" if v is None else str(v)) for k, v in r.items() if k is not None})
            if len(rows) > cap:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "finetune_too_many_rows",
                    f"this data has more than {cap} rows, the limit of one job",
                    max=cap,
                )
    except csv.Error as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_source_unreadable", "the data could not be read"
        ) from exc
    if not columns:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_source_unreadable", "the data could not be read"
        )
    return columns, rows


def _data_source(db: Session, user: Any, workspace_id: str, ds_id: str) -> DataSource:
    from pycaret_server.api.data_sources import _require_profile_access

    ds = db.get(DataSource, ds_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _require_profile_access(user, db, ds)
    return ds


def _usable_rows(mode: str, cfg: dict[str, Any], rows: list[dict[str, str]]) -> list[dict[str, str]]:
    if mode == "classification":
        need = (cfg["text_column"], cfg["label_column"])
    elif mode == "ner":
        need = (cfg["tokens_column"], cfg["tags_column"])
    else:
        need = (cfg["prompt_column"], cfg["response_column"])
    return [r for r in rows if all((r.get(c) or "").strip() for c in need)]


def _check_ner(cfg: dict[str, Any], rows: list[dict[str, str]]) -> None:
    for r in rows[:200]:
        if len(r[cfg["tokens_column"]].split()) != len(r[cfg["tags_column"]].split()):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "finetune_ner_misaligned",
                "every row needs as many tags as tokens (separated by spaces)",
            )


def _check_classes(cfg: dict[str, Any], rows: list[dict[str, str]]) -> None:
    labels = {r[cfg["label_column"]].strip() for r in rows}
    if len(labels) < 2 or len(labels) > 200:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_labels_invalid",
            "the label column needs between 2 and 200 different values",
            classes=len(labels),
        )


# ------------------------------------------------------------------- jobs


def _clean_name(raw: Any, default: str) -> str:
    name = raw.strip() if isinstance(raw, str) else ""
    name = name or default
    if not _NAME_OK.match(name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_name_invalid",
            "use up to 80 letters, digits, spaces or . : / ( ) + -",
        )
    return name


def _active_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(FinetuneJob)
            .where(
                FinetuneJob.workspace_id == workspace_id,
                FinetuneJob.status.in_(ACTIVE),
                FinetuneJob.deleted_at.is_(None),
            )
        )
        or 0
    )


def _admit(db: Session, workspace_id: str) -> None:
    account_limits.check_finetune_job(db, workspace_id)
    if _active_count(db, workspace_id) >= get_settings().finetune_max_active_per_workspace:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_job_active",
            "a fine-tuning job is already running in this workspace, wait for it to finish",
        )


def _agent_for(db: Session, workspace_id: str, agent_id: Any, need_gb: float | None) -> Any:
    from pycaret_server.agents.auth import status_of
    from pycaret_server.agents.service import ensure_agent_usable

    if not isinstance(agent_id, str) or not agent_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_agent_required",
            "pick a compute agent with a GPU to run the job",
        )
    agent = ensure_agent_usable(db, workspace_id, agent_id)
    if status_of(agent) != "online":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "compute_agent_offline",
            "that compute agent is offline; start it or train on the mymlflow server",
            agent=agent.name,
        )
    gpus = (agent.info or {}).get("gpus") or []
    if not gpus:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_agent_no_gpu",
            "that compute agent reports no GPU",
            agent=agent.name,
        )
    best = max((g.get("memory_gb") or 0) for g in gpus)
    if need_gb and best and best < need_gb:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_agent_gpu_too_small",
            f"this job needs about {need_gb:g} GB of GPU memory; the agent has {best:g} GB",
            need_gb=need_gb,
            have_gb=best,
        )
    return agent


def _register_name(cfg: dict[str, Any], raw: Any) -> None:
    if raw not in (None, ""):
        from pycaret_server.model_names import clean_model_name

        cfg["register_as"] = clean_model_name(raw)


def create_local_job(db: Session, user: Any, workspace_id: str, body: dict[str, Any]) -> FinetuneJob:
    mode = str(body.get("mode") or "")
    if mode not in spec.LOCAL_MODES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_mode_invalid",
            "unknown fine-tuning mode",
            mode=mode[:30],
        )
    ref = str(body.get("base_model") or "").strip()
    if not ref:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_model_required", "pick a base model"
        )
    info, model = resolve_model(ref, ack=bool(body.get("acknowledge_license")))
    if model is not None and mode not in model.finetune_modes:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_model_mode_unsupported",
            "this model cannot be fine-tuned this way",
            model=model.slug,
            mode=mode,
        )
    ds = _data_source(db, user, workspace_id, str(body.get("data_source_id") or ""))
    columns, rows = source_rows(db, ds)
    cfg = spec.normalize(mode, body.get("config") or {}, columns)
    rows = _usable_rows(mode, cfg, rows)
    if len(rows) < get_settings().finetune_min_rows:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_too_few_rows",
            f"at least {get_settings().finetune_min_rows} complete rows are needed",
            min=get_settings().finetune_min_rows,
            rows=len(rows),
        )
    if mode == "classification":
        _check_classes(cfg, rows)
    if mode == "ner":
        _check_ner(cfg, rows)
    need = spec.vram_needed(model, mode)
    agent = _agent_for(db, workspace_id, body.get("agent_id"), need)
    name = _clean_name(body.get("name"), f"{(model.name if model else ref)[:50]} - {mode}")
    _register_name(cfg, body.get("register_as"))
    _admit(db, workspace_id)
    base_ref = spec.hub_ref(info["hub_id"], info.get("revision"))
    job = FinetuneJob(
        id=str(uuid.uuid4()),
        workspace_id=workspace_id,
        created_by=user.id,
        name=name,
        mode=mode,
        status="queued",
        base_model=base_ref[:200],
        catalog_slug=model.slug if model else None,
        license_info=license_facts(info),
        data_source_id=ds.id,
        config=cfg,
        train_rows=len(rows),
        agent_id=agent.id,
        history=[],
    )
    db.add(job)
    db.flush()
    agent_job = spec.build_agent_job(job.id, mode, base_ref, cfg, vram_gb=need, data_source_id=ds.id)
    job.job_id = submit.get_submitter().submit(
        db,
        workspace_id=workspace_id,
        agent_id=agent.id,
        job=agent_job,
        kind="finetune",
        correlation_id=job.id,
    )
    db.commit()
    return job


def _hosted_config(columns: list[str], raw: dict[str, Any]) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "prompt_column": spec.column(columns, raw.get("prompt_column"), "prompt"),
        "response_column": spec.column(columns, raw.get("response_column"), "response"),
        "epochs": spec.number(raw, "epochs"),
        "eval_fraction": spec.number(raw, "eval_fraction"),
        "seed": spec.number(raw, "seed"),
    }
    if raw.get("batch_size") not in (None, ""):
        cfg["batch_size"] = spec.number(raw, "batch_size")
    mult = raw.get("learning_rate_multiplier")
    if mult not in (None, ""):
        if isinstance(mult, bool) or not isinstance(mult, (int, float)) or not 0.01 <= mult <= 20:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "finetune_param_invalid",
                "learning_rate_multiplier must be between 0.01 and 20",
                name="learning_rate_multiplier",
                min=0.01,
                max=20,
            )
        cfg["learning_rate_multiplier"] = float(mult)
    sp = raw.get("system_prompt")
    if isinstance(sp, str) and sp.strip():
        cfg["system_prompt"] = sp.strip()[:2000]
    return cfg


def create_hosted_job(db: Session, user: Any, workspace_id: str, body: dict[str, Any]) -> FinetuneJob:
    from pycaret_server.crypto import decrypt
    from pycaret_server.llm_endpoints.models import LlmProvider
    from pycaret_server.llm_endpoints.upstream import ProviderRT

    prov = db.get(LlmProvider, str(body.get("provider_id") or ""))
    if prov is None or prov.workspace_id != workspace_id or not prov.enabled:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_provider_not_found", "LLM provider not found")
    if prov.protocol != "openai":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_provider_unsupported",
            "only OpenAI-compatible providers can fine-tune",
            kind=prov.kind,
        )
    model = str(body.get("base_model") or "").strip()
    if not model or len(model) > 160:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "finetune_model_required", "pick a base model"
        )
    ds = _data_source(db, user, workspace_id, str(body.get("data_source_id") or ""))
    columns, rows = source_rows(db, ds)
    cfg = _hosted_config(columns, body.get("config") or {})
    pc, rc = cfg["prompt_column"], cfg["response_column"]
    pairs = [
        {"prompt": r[pc], "response": r[rc]}
        for r in rows
        if r.get(pc, "").strip() and r.get(rc, "").strip()
    ]
    if len(pairs) < get_settings().finetune_min_rows:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "finetune_too_few_rows",
            f"at least {get_settings().finetune_min_rows} complete rows are needed",
            min=get_settings().finetune_min_rows,
            rows=len(pairs),
        )
    tr_idx, ev_idx = split_indices(len(pairs), cfg["eval_fraction"], cfg["seed"])
    train = hosted.chat_jsonl([pairs[i] for i in tr_idx], cfg.get("system_prompt"))
    valid = hosted.chat_jsonl([pairs[i] for i in ev_idx], cfg.get("system_prompt")) if ev_idx else None
    cap = get_settings().finetune_hosted_max_bytes
    if len(train) > cap:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "finetune_data_too_large",
            "the training file is too large for a provider job",
            max_mb=cap // 1_000_000,
        )
    name = _clean_name(body.get("name"), f"{model[:50]} - hosted")
    _register_name(cfg, body.get("register_as"))
    _admit(db, workspace_id)
    rt = ProviderRT(
        prov.id,
        prov.name,
        prov.kind,
        prov.protocol,
        prov.base_url,
        decrypt(prov.api_key_encrypted) if prov.api_key_encrypted else None,
    )
    hyper: dict[str, Any] = {"n_epochs": cfg["epochs"]}
    if "batch_size" in cfg:
        hyper["batch_size"] = cfg["batch_size"]
    if "learning_rate_multiplier" in cfg:
        hyper["learning_rate_multiplier"] = cfg["learning_rate_multiplier"]
    suffix = re.sub(r"[^A-Za-z0-9_-]", "", name)[:18] or None
    provider_job = hosted.start(rt, model, train, valid, hyper, suffix)
    job = FinetuneJob(
        workspace_id=workspace_id,
        created_by=user.id,
        name=name,
        mode="hosted",
        status="queued",
        base_model=model,
        license_info={"license": "provider terms", "commercial_use": "conditions"},
        data_source_id=ds.id,
        config=cfg,
        train_rows=len(tr_idx),
        provider_id=prov.id,
        provider_job_id=provider_job[:120],
        history=[],
        started_at=datetime.now(UTC),
    )
    db.add(job)
    db.commit()
    return job


def get_job(db: Session, job_id: str) -> FinetuneJob:
    job = db.get(FinetuneJob, job_id)
    if job is None or job.deleted_at is not None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "finetune_job_not_found", "fine-tuning job not found")
    return job


def serialise(job: FinetuneJob, *, detail: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": job.id,
        "workspace_id": job.workspace_id,
        "name": job.name,
        "mode": job.mode,
        "status": job.status,
        "base_model": job.base_model,
        "catalog_slug": job.catalog_slug,
        "license": job.license_info or {},
        "data_source_id": job.data_source_id,
        "train_rows": job.train_rows,
        "progress": job.progress,
        "agent_id": job.agent_id,
        "provider_id": job.provider_id,
        "provider_model": job.provider_model,
        "registered_model_id": job.registered_model_id,
        "registered_version_id": job.registered_version_id,
        "error_code": job.error_code,
        "error_params": job.error_params or {},
        "base_metrics": job.base_metrics,
        "tuned_metrics": job.tuned_metrics,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "created_by": job.created_by,
    }
    if detail:
        out["config"] = dict(job.config or {})
        out["history"] = list(job.history or [])
        out["note"] = job.note
        out["artifact_uri"] = job.artifact_uri
    return out


# ------------------------------------------------- results from the agent


def _finite(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def clean_metrics(raw: Any) -> dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for k, v in list(raw.items())[:30]:
        f = _finite(v)
        if f is not None and isinstance(k, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,39}", k):
            out[k] = f
    return out


def _by_ft_id(db: Session, ft_id: str) -> FinetuneJob | None:
    job = db.get(FinetuneJob, ft_id)
    return job if job is not None and job.mode != "hosted" else None


_POINT_KEYS = ("step", "epoch", "loss", "eval_loss", "lr", "accuracy", "f1", "macro_f1", "progress")


def record_progress(db: Session, ft_id: str, points: list[dict[str, Any]]) -> int:
    """Append loss / metric points the script printed. Returns how many were kept."""
    job = _by_ft_id(db, ft_id)
    if job is None or job.status in TERMINAL:
        return 0
    cap = get_settings().finetune_max_history_points
    hist = list(job.history or [])
    kept = 0
    for p in points[:200]:
        if not isinstance(p, dict):
            continue
        row = {k: f for k in _POINT_KEYS if (f := _finite(p.get(k))) is not None}
        if not row:
            continue
        hist.append(row)
        kept += 1
        if "progress" in row:
            job.progress = min(1.0, max(0.0, row["progress"]))
    if len(hist) > cap:  # thin the old half, keep the newest points whole
        half = cap // 2
        hist = hist[:half][::2] + hist[half:][-(cap - len(hist[:half][::2])) :]
    job.history = hist
    if job.status == "queued":
        job.status = "running"
        job.started_at = job.started_at or datetime.now(UTC)
    db.commit()
    return kept


_KNOWN_FAILURES = frozenset(
    {
        "finetune_dependency_missing",
        "finetune_out_of_memory",
        "finetune_data_invalid",
        "finetune_model_download_failed",
        "finetune_training_failed",
    }
)


def record_failure(db: Session, ft_id: str, code: str, message: str = "") -> None:
    job = _by_ft_id(db, ft_id)
    if job is None or job.status in TERMINAL:
        return
    job.status = "failed"
    job.error_code = code if code in _KNOWN_FAILURES else "finetune_training_failed"
    job.error_params = {"detail": re.sub(r"[\x00-\x1f]", " ", message)[:300]} if message else {}
    job.finished_at = datetime.now(UTC)
    db.commit()


def record_result(db: Session, ft_id: str, result: dict[str, Any]) -> FinetuneJob | None:
    """Apply ``result.json`` of the training script (the agent protocol calls this at finish)."""
    job = _by_ft_id(db, ft_id)
    if job is None or job.status in TERMINAL:
        return None
    if not isinstance(result, dict):
        record_failure(db, ft_id, "finetune_training_failed", "bad result")
        return None
    if result.get("error"):
        record_failure(db, ft_id, str(result.get("error_code") or ""), str(result.get("error"))[:300])
        return None
    base, tuned = clean_metrics(result.get("base_metrics")), clean_metrics(result.get("tuned_metrics"))
    samples: list[dict[str, str]] = []
    for s in (result.get("samples") or [])[:20]:
        if isinstance(s, dict):
            samples.append({k: str(s.get(k, ""))[:600] for k in ("input", "expected", "base", "tuned")})
    sub = "adapter" if job.mode in ("llm_lora", "llm_qlora") else "model"
    job.base_metrics, job.tuned_metrics, job.samples = base, tuned, samples
    job.artifact_uri = f"agent://{job.agent_id}/{job.id}/{sub}"
    job.status, job.progress = "succeeded", 1.0
    job.finished_at = datetime.now(UTC)
    db.flush()
    name = (job.config or {}).get("register_as")
    if name:
        register(db, job, str(name), user_id=job.created_by)
    db.commit()
    return job


# --------------------------------------------------------------- registry


def _register_version(
    db: Session,
    workspace_id: str,
    name: str,
    user_id: str | None,
    *,
    stored_path: str,
    params: dict[str, Any],
    metrics_: dict[str, float],
    notes: str | None,
) -> RegisteredModelVersion:
    rm = db.scalar(
        select(RegisteredModel).where(
            RegisteredModel.workspace_id == workspace_id, RegisteredModel.name == name
        )
    )
    if rm is None:
        rm = RegisteredModel(
            workspace_id=workspace_id,
            name=name,
            created_by=user_id,
            owner_user_id=user_id,
            tags=["foundation-model"],
        )
        db.add(rm)
        db.flush()
    last = (
        db.scalar(
            select(func.max(RegisteredModelVersion.version)).where(
                RegisteredModelVersion.registered_model_id == rm.id
            )
        )
        or 0
    )
    v = RegisteredModelVersion(
        registered_model_id=rm.id,
        version=int(last) + 1,
        stored_path=stored_path[:1024],
        params=params,
        metrics=metrics_,
        status="staging",
        promoted_by=user_id,
        promoted_at=datetime.now(UTC),
        notes=notes,
    )
    db.add(v)
    db.flush()
    from pycaret_server import validation

    # Independent validation (when the workspace requires it) decides whether it becomes current.
    if validation.may_become_current(
        db, workspace_id=workspace_id, version=v, actor_id=user_id, action="finetune_register", label=name,
        open_request_note="Registered from a fine-tuning job.",
    ):
        rm.current_version_id = v.id
    return v


def failure_error(job: FinetuneJob) -> ApiError:
    """The recorded failure of a job as a coded error, so clients show a translated cause."""
    detail = str((job.error_params or {}).get("detail") or "")
    code = job.error_code
    if code == "finetune_dependency_missing":
        return ApiError(409, "finetune_dependency_missing", "a library is missing on the agent", detail=detail)
    if code == "finetune_out_of_memory":
        return ApiError(409, "finetune_out_of_memory", "the GPU ran out of memory", detail=detail)
    if code == "finetune_data_invalid":
        return ApiError(409, "finetune_data_invalid", "the training data could not be used", detail=detail)
    if code == "finetune_model_download_failed":
        return ApiError(409, "finetune_model_download_failed", "the base model could not be downloaded", detail=detail)
    return ApiError(409, "finetune_training_failed", "the training failed", detail=detail)


def register(db: Session, job: FinetuneJob, name: str, *, user_id: str | None) -> RegisteredModelVersion:
    """Record a finished job's model (adapter, merged model or provider model) in the registry."""
    if job.status == "failed":
        raise failure_error(job)
    if job.status != "succeeded":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_job_state",
            f"the job is {job.status}, so this action does not apply",
            status_=job.status,
        )
    flavor = {"llm_lora": "hf-peft", "llm_qlora": "hf-peft", "hosted": "provider-hosted"}.get(
        job.mode, "hf-transformers"
    )
    path = (
        f"provider://{job.provider_id}/{job.provider_model}"
        if job.mode == "hosted"
        else (job.artifact_uri or "")
    )
    params = {
        "flavor": flavor,
        "finetune_job_id": job.id,
        "base_model": job.base_model,
        "mode": job.mode,
        "license": job.license_info or {},
        "held_by": "provider" if job.mode == "hosted" else "agent",
    }
    v = _register_version(
        db,
        job.workspace_id,
        name,
        user_id,
        stored_path=path,
        params=params,
        metrics_=dict(job.tuned_metrics or {}),
        notes=f"Fine-tuned from {job.base_model} ({job.mode})",
    )
    job.registered_model_id, job.registered_version_id = v.registered_model_id, v.id
    return v


def import_model(
    db: Session, user: Any, workspace_id: str, ref: str, *, ack: bool, name: str | None
) -> dict[str, Any]:
    """Record a catalog (or Hub) model in the registry. No weights are downloaded by the server."""
    from pycaret_server.model_names import clean_model_name

    info, model = resolve_model(ref, ack=ack)
    reg_name = clean_model_name(name or (model.name if model else ref))
    v = _register_version(
        db,
        workspace_id,
        reg_name,
        user.id,
        stored_path=f"hf://{spec.hub_ref(info['hub_id'], info.get('revision'))}",
        params={
            "flavor": "huggingface",
            "source": "hub",
            "hub_id": info["hub_id"],
            "license": license_facts(info),
            "kind": model.kind if model else None,
            "catalog_slug": model.slug if model else None,
            "weights": "not stored: downloaded by the compute agent or serving host",
        },
        metrics_={},
        notes="Imported from the foundation model catalog",
    )
    db.commit()
    return {
        "registered_model_id": v.registered_model_id,
        "version_id": v.id,
        "version": v.version,
        "name": reg_name,
        "license": license_facts(info),
    }


# --------------------------------------------------------- control + hosted


def _runtime(db: Session, job: FinetuneJob) -> Any:
    from pycaret_server.crypto import decrypt
    from pycaret_server.llm_endpoints.models import LlmProvider
    from pycaret_server.llm_endpoints.upstream import ProviderRT

    prov = db.get(LlmProvider, job.provider_id or "")
    if prov is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "llm_provider_not_found", "LLM provider not found")
    return ProviderRT(
        prov.id,
        prov.name,
        prov.kind,
        prov.protocol,
        prov.base_url,
        decrypt(prov.api_key_encrypted) if prov.api_key_encrypted else None,
    )


def refresh(db: Session, job: FinetuneJob) -> FinetuneJob:
    """Poll the provider for a hosted job in progress."""
    if job.mode != "hosted" or job.status in TERMINAL or not job.provider_job_id:
        return job
    res = hosted.poll(_runtime(db, job), job.provider_job_id)
    if res["status"] == "succeeded":
        job.status, job.progress, job.finished_at = "succeeded", 1.0, datetime.now(UTC)
        job.provider_model = str(res.get("model") or "")[:200] or None
        if not job.provider_model:
            job.status, job.error_code = "failed", "finetune_provider_error"
            job.error_params = {"reason": "no_model", "provider_status": 0}
        elif (job.config or {}).get("register_as"):
            register(db, job, str(job.config["register_as"]), user_id=job.created_by)
    elif res["status"] in ("failed", "cancelled"):
        job.status, job.finished_at = res["status"], datetime.now(UTC)
        if res["status"] == "failed":
            job.error_code = "finetune_provider_error"
            job.error_params = {"reason": "job_failed", "provider_status": 0}
    elif res["status"] == "running" and job.status == "queued":
        job.status = "running"
    db.commit()
    return job


def cancel(db: Session, job: FinetuneJob) -> FinetuneJob:
    if job.status not in ACTIVE:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_job_state",
            f"the job is {job.status}, so this action does not apply",
            status_=job.status,
        )
    if job.mode == "hosted" and job.provider_job_id:
        hosted.cancel(_runtime(db, job), job.provider_job_id)
    elif job.job_id:
        submit.get_submitter().cancel(db, job.job_id)
    job.status, job.finished_at = "cancelled", datetime.now(UTC)
    db.commit()
    return job


def soft_delete(db: Session, job: FinetuneJob) -> None:
    if job.status in ACTIVE:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_job_state",
            f"the job is {job.status}, so this action does not apply",
            status_=job.status,
        )
    job.deleted_at = datetime.now(UTC)
    db.commit()


# ------------------------------------------------------------- comparison


def comparison(job: FinetuneJob) -> dict[str, Any]:
    rows = metrics.compare(dict(job.base_metrics or {}), dict(job.tuned_metrics or {}))
    better = sum(1 for r in rows if r["improved"])
    verdict = "none" if not rows else "better" if better == len(rows) else "mixed" if better else "worse"
    return {
        "job_id": job.id,
        "status": job.status,
        "base_model": job.base_model,
        "tuned_model": job.provider_model or job.artifact_uri,
        "metrics": rows,
        "verdict": verdict,
        "samples": list(job.samples or []),
        "eval_run_id": (job.config or {}).get("eval_run_id"),
    }


def evaluate_hosted(
    db: Session,
    user: Any,
    job: FinetuneJob,
    *,
    base_endpoint: str,
    tuned_endpoint: str,
    checks: list[dict[str, Any]] | None,
    app: Any,
) -> dict[str, Any]:
    """LLM evaluation (test set = the job's eval split) of the base and the tuned endpoint."""
    from pycaret_server.llm_eval import service as ev
    from pycaret_server.llm_eval.models import LlmEvalSet

    if job.mode != "hosted" or job.status != "succeeded":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "finetune_job_state",
            f"the job is {job.status}, so this action does not apply",
            status_=job.status,
        )
    ev.require_enabled()
    ds = db.get(DataSource, job.data_source_id or "")
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    cfg = job.config or {}
    pc, rc = cfg["prompt_column"], cfg["response_column"]
    _cols, rows = source_rows(db, ds)
    pairs = [r for r in rows if r.get(pc, "").strip() and r.get(rc, "").strip()]
    _tr, ev_idx = split_indices(len(pairs), cfg["eval_fraction"], cfg["seed"])
    caps = ev.limits(db, job.workspace_id)
    raw = [{"input": pairs[i][pc], "expected": pairs[i][rc]} for i in ev_idx[: caps["max_rows"]]]
    clean = ev.normalize_rows(raw, caps)
    s = LlmEvalSet(
        workspace_id=job.workspace_id,
        name=f"ft-{job.id[:8]}-{datetime.now(UTC):%H%M%S}"[:80],
        description=f"Eval split of fine-tuning job {job.name}"[:500],
        created_by=user.id,
    )
    db.add(s)
    db.flush()
    ev.replace_rows(db, s, clean)
    db.commit()
    run = ev.create_run(
        db,
        user,
        s,
        candidates=[
            {"endpoint": base_endpoint, "label": "base"},
            {"endpoint": tuned_endpoint, "label": "fine-tuned"},
        ],
        checks=checks or [{"type": "exact"}],
        judge=None,
        budget_usd=None,
        max_tokens=min(512, get_settings().llm_eval_max_tokens),
        app=app,
    )
    job.config = {**(job.config or {}), "eval_run_id": run.id}
    db.commit()
    return {"eval_run_id": run.id, "set_id": s.id, "rows": len(clean)}


# ------------------------------------------------------------------ deploy


def deploy_gateway(
    db: Session,
    user: Any,
    workspace_id: str,
    *,
    model_name: str,
    base_url: str | None,
    api_key: str | None,
    endpoint_name: str,
    kind: str = "vllm",
    provider_id: str | None = None,
) -> dict[str, Any]:
    """Expose a model through the LLM gateway: a provider (the user's server) and an endpoint."""
    from pycaret_server.llm_endpoints import manage

    if provider_id is None:
        prov = manage.create_provider(
            workspace_id,
            manage.ProviderWrite(
                name=f"{endpoint_name}-server"[:64], kind=kind, base_url=base_url, api_key=api_key
            ),
            user,
            db,
        )
        provider_id = prov.id
    caps = manage._plan_caps(db, workspace_id)  # noqa: SLF001
    payload = manage.EndpointWrite(
        name=endpoint_name,
        primary_provider_id=provider_id,
        primary_model=model_name,
        monthly_budget_usd=caps["max_budget_usd"] if caps else None,
        rate_limit_per_min=caps["max_rate_per_min"] if caps else None,
        max_output_tokens=min(1024, caps["max_output_tokens"]) if caps else 1024,
    )
    ep = manage.create_endpoint(workspace_id, payload, user, db)
    return {"endpoint": ep, "provider_id": provider_id}


def deploy_agent(
    db: Session,
    workspace_id: str,
    model: catalog.FoundationModel,
    agent_id: Any,
    port: int,
) -> dict[str, Any]:
    """Ask a GPU agent to serve the model with an OpenAI-compatible server."""
    agent = _agent_for(db, workspace_id, agent_id, model.vram_infer_gb)
    ft_id = str(uuid.uuid4())
    command = [
        "python", "-I", "-m", "vllm.entrypoints.openai.api_server",
        "--model", model.hub_id, "--port", str(int(port)), "--host", "0.0.0.0",
    ]  # fmt: skip
    job = spec.AgentJob(
        command,
        {"HF_HUB_DISABLE_TELEMETRY": "1", "FT_JOB_ID": ft_id},
        {"data": [], "outputs": []},
        {"gpu": 1, "min_vram_gb": model.vram_infer_gb, "kind": "serve", "timeout_seconds": 0},
    )
    row_id = submit.get_submitter().submit(
        db, workspace_id=workspace_id, agent_id=agent.id, job=job, kind="serve", correlation_id=ft_id
    )
    db.commit()
    return {"job_id": row_id, "agent_id": agent.id, "command": spec.shell_preview(job), "port": port}
