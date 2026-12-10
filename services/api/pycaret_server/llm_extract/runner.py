"""Preview and batch run of zero-shot labeling / extraction.

Every model call goes through ``LLMRouter`` with ``redact=True`` (the workspace's own key,
the egress guard, an audit row without prompt or answer). The model's JSON is validated by
``core.validate_batch``; nothing it says is executed. The only side effect, a new dataset
version with the added columns, is written by this module after the user approved the job.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import tempfile
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, Dataset, Job, LLMExtractJob, get_session
from pycaret_server.errors import ApiError
from pycaret_server.llm.router import (
    ConsultationContext,
    ConsultationFailed,
    NoLLMConfigured,
    get_router,
)
from pycaret_server.llm_extract import core

_log = logging.getLogger(__name__)

JOB_KIND = "llm_extract"
CONSULTATION_TYPE = "text_extraction"
CHECKPOINT_EVERY = 5
STALE_AFTER = timedelta(minutes=15)
ACTIVE = ("queued", "running")
SNIPPET_CHARS = 120


# ------------------------------------------------------------------- source


def source_bytes(db: Session, ds: DataSource) -> bytes:
    """The CSV of a data source (upload, or the latest snapshot of a database / link source)."""
    from pycaret_server.api.ask_data import _source_blob

    blob = _source_blob(ds, db)
    if len(blob) > get_settings().extract_max_bytes:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "extract_source_too_large",
            f"the data is too large to process (limit {get_settings().extract_max_bytes // 1_000_000} MB)",
            max_mb=get_settings().extract_max_bytes // 1_000_000,
        )
    return blob


def read_frame(blob: bytes) -> Any:
    """Every cell as a string, exactly as stored; refuses more rows than the job cap."""
    import pandas as pd

    cap = get_settings().extract_max_rows
    try:
        df = pd.read_csv(
            io.BytesIO(blob), dtype=str, keep_default_na=False, nrows=cap + 1, low_memory=False
        )
    except (ValueError, OSError, pd.errors.ParserError) as exc:
        raise ApiError(
            status.HTTP_410_GONE, "extract_source_unreadable", "the data could not be read"
        ) from exc
    if len(df) > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_too_many_rows",
            f"this data has more than {cap} rows, the limit of one job",
            max=cap,
        )
    return df


def blob_hash(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def provider_allows_rows(db: Session, workspace_id: str) -> tuple[bool, str | None]:
    """``(allowed, provider_name)``; a provider with ``config.allow_data_sharing == false`` is closed."""
    setting = get_router().get_active_setting(db, workspace_id)
    if setting is None:
        return True, None
    cfg = setting.config or {}
    return cfg.get("allow_data_sharing") is not False, setting.provider


# --------------------------------------------------------------- model calls


class BatchOutcome:
    def __init__(self, results: dict[int, core.RowResult], tokens: int) -> None:
        self.results = results
        self.tokens = tokens


def _call(
    db: Session,
    *,
    workspace_id: str,
    user_id: str,
    spec: dict[str, Any],
    items: list[tuple[int, str]],
    variant: str = "a",
) -> BatchOutcome:
    system, user = core.build_prompts(spec, items, variant)
    ctx = ConsultationContext(
        workspace_id=workspace_id,
        user_id=user_id,
        consultation_type=CONSULTATION_TYPE,
        system=system,
        user=user,
        output_schema=core.OUTPUT_SCHEMA,
        language=None,
        max_tokens=min(4000, 200 + len(items) * (core.answer_tokens_per_item(spec) + 20)),
        redact=True,
    )
    try:
        advice, _row = get_router().consult(db, ctx)
    except NoLLMConfigured as exc:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "extract_llm_unavailable",
            "no AI model is set up for this workspace",
        ) from exc
    except ConsultationFailed as exc:
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY, "extract_llm_failed", "the AI model call failed"
        ) from exc
    tokens = (
        core.estimate_tokens(system)
        + core.estimate_tokens(user)
        + core.estimate_tokens(json.dumps(advice.suggested_config_json, default=str))
    )
    return BatchOutcome(
        core.validate_batch(
            spec, [i for i, _ in items], advice.suggested_config_json, dict(items)
        ),
        tokens,
    )


def _chunks(seq: list[Any], n: int) -> list[list[Any]]:
    return [seq[i : i + n] for i in range(0, len(seq), n)]


def _clean_cells(df: Any, spec: dict[str, Any], indices: list[int]) -> dict[int, str]:
    cap = get_settings().extract_cell_chars
    col = df[spec["text_column"]]
    out: dict[int, str] = {}
    for i in indices:
        text, _cut = core.prepare_cell(col.iloc[i], spec, cap)
        out[i] = text
    return out


# ------------------------------------------------------------------ preview


def _workspace_tokens_today(db: Session, workspace_id: str, *, exclude: str | None = None) -> int:
    since = datetime.now(UTC) - timedelta(hours=24)
    stmt = select(func.coalesce(func.sum(LLMExtractJob.tokens_used), 0)).where(
        LLMExtractJob.workspace_id == workspace_id, LLMExtractJob.updated_at >= since
    )
    if exclude:
        stmt = stmt.where(LLMExtractJob.id != exclude)
    return int(db.scalar(stmt) or 0)


def preview(
    db: Session, ds: DataSource, user_id: str, raw_spec: dict[str, Any]
) -> LLMExtractJob:
    """Run the spec on up to 20 rows and keep the outcome as a ``previewed`` job."""
    blob = source_bytes(db, ds)
    df = read_frame(blob)
    try:
        spec = core.normalize_spec(raw_spec, [str(c) for c in df.columns])
    except core.SpecError as exc:
        raise _spec_error(exc) from exc
    settings = get_settings()
    cells = _clean_cells(df, spec, list(range(len(df))))
    filled = [i for i, t in cells.items() if t]
    if not filled:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_no_text",
            "the chosen column has no text to read",
        )
    if _workspace_tokens_today(db, ds.workspace_id) >= settings.extract_daily_tokens_workspace > 0:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "extract_daily_cap",
            "this workspace reached its daily limit for this feature, try again tomorrow",
            headers={"Retry-After": "3600"},
        )
    import random

    rng = random.Random(0)
    sample = sorted(rng.sample(filled, min(core.PREVIEW_ROWS, len(filled))))

    tokens = 0
    results: dict[int, core.RowResult] = {}
    for chunk in _chunks(sample, settings.extract_batch_rows):
        out = _call(
            db,
            workspace_id=ds.workspace_id,
            user_id=user_id,
            spec=spec,
            items=[(i, cells[i]) for i in chunk],
        )
        tokens += out.tokens
        results.update(out.results)
    if all(r.reason == "no_answer" for r in results.values()):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_llm_unusable",
            "the AI model did not return answers we can use",
        )

    pairs: list[tuple[str, core.RowResult]] = []
    rows_out: list[dict[str, Any]] = []
    truth_col = spec.get("true_label_column")
    for i in sample:
        res = results[i]
        entry = {
            "row": i + 1,
            "snippet": cells[i][:SNIPPET_CHARS],
            "values": res.values,
            "band": res.band,
            "reasons": res.reasons,
            "undetermined": res.undetermined,
            "reason": res.reason,
        }
        if truth_col:
            truth = str(df[truth_col].iloc[i])
            entry["true"] = truth
            pairs.append((truth, res))
        rows_out.append(entry)

    system, user = core.build_prompts(spec, [(0, "")])
    overhead = core.estimate_tokens(system) + core.estimate_tokens(user)
    item_tokens = sum(core.estimate_tokens(cells[i]) + 12 for i in sample) / len(sample)
    calls = math.ceil(len(filled) / settings.extract_batch_rows)
    est_in = int(calls * overhead + item_tokens * len(filled))
    est_out = int(len(filled) * core.answer_tokens_per_item(spec))
    estimate = {
        "rows": len(df),
        "rows_with_text": len(filled),
        "calls": calls,
        "tokens_in": est_in,
        "tokens_out": est_out,
        "tokens_total": est_in + est_out,
        # A second, independent pass over a share of the rows costs about the same per row.
        "agreement_tokens_full": est_in + est_out,
        "agreement_default_fraction": default_agreement_fraction(len(filled)),
        "agreement_auto_rows": settings.extract_agreement_auto_rows,
    }
    job = LLMExtractJob(
        workspace_id=ds.workspace_id,
        data_source_id=ds.id,
        user_id=user_id,
        status="previewed",
        mode=spec["mode"],
        text_column=spec["text_column"],
        spec=spec,
        source_hash=blob_hash(blob),
        total_rows=len(df),
        tokens_used=tokens,
        provider=(get_router().get_active_setting(db, ds.workspace_id) or _NoSetting).provider,
        preview={
            "rows": rows_out,
            "estimate": estimate,
            "accuracy": core.accuracy(spec, pairs),
            "undetermined": sum(1 for r in results.values() if r.undetermined),
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def default_agreement_fraction(rows_with_text: int) -> float:
    """Every row when that is cheap (few rows), otherwise a share of them."""
    s = get_settings()
    return 1.0 if rows_with_text <= s.extract_agreement_auto_rows else float(s.extract_agreement_sample)


class _NoSetting:
    provider = None


def _spec_error(exc: core.SpecError) -> ApiError:
    code = exc.code
    p = exc.params
    if code == "extract_column_not_found":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_column_not_found",
            f"the column {p.get('column', '')!r} is not in the data",
            column=p.get("column", ""),
        )
    if code == "extract_labels_invalid":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_labels_invalid",
            f"give between {p.get('min')} and {p.get('max')} different labels",
            min=p.get("min"),
            max=p.get("max"),
        )
    if code == "extract_fields_invalid":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_fields_invalid",
            f"the field {p.get('name', '')!r} is not valid",
            name=p.get("name", ""),
            max=p.get("max"),
        )
    if code == "extract_examples_invalid":
        return ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "extract_examples_invalid",
            "the examples are not valid",
            max=p.get("max"),
        )
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "extract_spec_invalid",
        "the request is not valid",
        problem=str(p.get("problem", ""))[:40],
    )


# --------------------------------------------------------------------- jobs


def is_stale(job: LLMExtractJob) -> bool:
    updated = job.updated_at
    if updated is not None and updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    return job.status == "running" and updated is not None and datetime.now(UTC) - updated > STALE_AFTER


def other_active_job(db: Session, workspace_id: str, exclude: str) -> bool:
    rows = db.scalars(
        select(LLMExtractJob).where(
            LLMExtractJob.workspace_id == workspace_id,
            LLMExtractJob.status.in_(ACTIVE),
            LLMExtractJob.id != exclude,
        )
    ).all()
    return any(not is_stale(r) for r in rows)


def enqueue(db: Session, job: LLMExtractJob) -> None:
    """Mark the job queued, create its queue row and submit it."""
    q = Job(kind=JOB_KIND, status="queued", payload={"extract_id": job.id}, max_attempts=1)
    db.add(q)
    db.flush()
    job.job_id = q.id
    job.status = "queued"
    job.stop_reason = None
    job.error_code = None
    job.finished_at = None
    db.commit()
    submit(job.id, q.id)


_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(
                max_workers=get_settings().extract_workers, thread_name_prefix="pyc-extract"
            )
        return _executor


def submit(extract_id: str, job_id: str | None) -> Future | None:
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _get_executor().submit(run_inprocess, extract_id, job_id)


def run_inprocess(extract_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        q = session.get(Job, job_id) if job_id else None
        if q is not None:
            q.status = "running"
            q.started_at = datetime.now(UTC)
            q.attempts += 1
            session.commit()
        try:
            final = execute(extract_id)
        except Exception:  # noqa: BLE001 - execute records its own failures
            _log.exception("extract job %s crashed", extract_id)
            final = "failed"
        if q is not None:
            q.status = "succeeded" if final == "succeeded" else "failed"
            q.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="llm_extract"``."""
    extract_id = (job.payload or {}).get("extract_id")
    row = session.get(LLMExtractJob, extract_id) if extract_id else None
    if row is None or row.job_id != job.id:
        raise ValueError("job payload does not match its extraction job")
    execute(extract_id)


def _set(session: Session, extract_id: str, allowed: tuple[str, ...], **values: Any) -> bool:
    res = session.execute(
        update(LLMExtractJob)
        .where(LLMExtractJob.id == extract_id, LLMExtractJob.status.in_(allowed))
        .values(updated_at=datetime.now(UTC), **values)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return bool(res.rowcount)


def _pause(session: Session, extract_id: str, reason: str, code: str | None, **values: Any) -> str:
    _set(session, extract_id, ("running",), status="paused", stop_reason=reason, error_code=code, **values)
    return "paused"


def execute(extract_id: str) -> str:
    """Run (or continue) a job to its end; returns the final status."""
    session = get_session()
    try:
        job = session.get(LLMExtractJob, extract_id)
        if job is None:
            return "failed"
        if not _set(
            session,
            extract_id,
            ("queued",),
            status="running",
            started_at=job.started_at or datetime.now(UTC),
        ):
            return job.status  # cancelled while queued, or already taken
        session.refresh(job)
        return _run(session, job)
    except ApiError as exc:
        session.rollback()
        _set(session, extract_id, ("queued", "running"), status="failed", error_code=exc.code,
             finished_at=datetime.now(UTC))
        return "failed"
    except Exception:  # noqa: BLE001
        session.rollback()
        _log.exception("extract job %s failed", extract_id)
        _set(session, extract_id, ("queued", "running"), status="failed",
             error_code="extract_output_failed", finished_at=datetime.now(UTC))
        return "failed"
    finally:
        session.close()


def _run(session: Session, job: LLMExtractJob) -> str:
    settings = get_settings()
    ds = session.get(DataSource, job.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    blob = source_bytes(session, ds)
    if blob_hash(blob) != job.source_hash:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "extract_source_changed",
            "the data changed since the preview; preview it again",
        )
    df = read_frame(blob)
    del blob
    spec = job.spec
    allowed, _provider = provider_allows_rows(session, job.workspace_id)
    if not allowed:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "extract_sharing_disabled",
            "this workspace does not allow sending rows to the AI provider",
        )
    results: dict[int, core.RowResult] = {
        int(k): core.RowResult.from_json(v) for k, v in (job.results or {}).items()
    }
    cells = _clean_cells(df, spec, [i for i in range(len(df)) if i not in results])
    todo = [i for i in range(len(df)) if i not in results]
    for i in todo:
        if not cells[i]:
            results[i] = core.empty_row(spec)
    pending = [i for i in todo if cells[i]]
    tokens = job.tokens_used
    budget = job.budget_tokens or 0
    others = _workspace_tokens_today(session, job.workspace_id, exclude=job.id)
    daily = settings.extract_daily_tokens_workspace
    batches_since = 0

    def checkpoint() -> bool:
        return _set(
            session,
            job.id,
            ("running",),
            results={str(k): v.as_json() for k, v in results.items()},
            done_rows=len(results),
            undetermined_rows=sum(1 for r in results.values() if r.undetermined),
            tokens_used=tokens,
        )

    def call_with_retry(items: list[tuple[int, str]], variant: str) -> BatchOutcome:
        kwargs = {
            "workspace_id": job.workspace_id,
            "user_id": job.user_id,
            "spec": spec,
            "items": items,
            "variant": variant,
        }
        try:
            return _call(session, **kwargs)
        except ApiError as exc:
            if exc.code != "extract_llm_failed":
                raise
            return _call(session, **kwargs)  # one retry of a failed call

    def run_pass(rows: list[int], variant: str, on_done: Any) -> str | None:
        """Send ``rows`` in batches; ``None`` when all went through, else the status to stop with."""
        nonlocal tokens, batches_since
        for chunk in _chunks(rows, settings.extract_batch_rows):
            session.refresh(job)
            if job.status != "running":
                return job.status  # cancelled
            items = [(i, cells[i]) for i in chunk]
            system, user = core.build_prompts(spec, items, variant)
            need = (
                core.estimate_tokens(system)
                + core.estimate_tokens(user)
                + len(items) * core.answer_tokens_per_item(spec)
            )
            if budget and tokens + need > budget:
                checkpoint()
                return _pause(session, job.id, "budget", None)
            if daily and others + tokens + need > daily:
                checkpoint()
                return _pause(session, job.id, "daily_cap", None)
            try:
                out = call_with_retry(items, variant)
            except ApiError as exc:
                checkpoint()
                return _pause(session, job.id, "provider_error", exc.code)
            tokens += out.tokens
            on_done(out.results)
            batches_since += 1
            if batches_since >= CHECKPOINT_EVERY:
                batches_since = 0
                if not checkpoint():
                    return "cancelled"
        return None

    stopped = run_pass(pending, "a", results.update)
    if stopped:
        return stopped

    # Second, independent reading of a share of the rows: disagreement lowers the band.
    fraction = float(spec.get("agreement_fraction") or 0)
    picked = [
        i
        for i in core.pick_for_agreement(job.id, core.agreement_candidates(results), fraction)
        if results[i].agree is None
    ]
    if picked:
        cells.update(_clean_cells(df, spec, [i for i in picked if i not in cells]))

        def second_opinion(second: dict[int, core.RowResult]) -> None:
            for i, other in second.items():
                core.apply_agreement(spec, results[i], other)

        stopped = run_pass(picked, "b", second_opinion)
        if stopped:
            return stopped
    if not checkpoint():
        session.refresh(job)
        return job.status
    session.refresh(job)
    if job.status != "running":
        return job.status
    return _finish(session, job, ds, df, results)


# ------------------------------------------------------------------- output


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def output_frame(
    job: LLMExtractJob, df: Any, results: dict[int, core.RowResult], reviews: dict[int, dict[str, Any]]
) -> tuple[Any, list[str]]:
    """The data with the added columns: answer(s), confidence band, reasons, reviewed, undetermined.

    People's corrections win over the AI's answer. Columns added by an earlier build of the same
    job are replaced, so an export after a finished run does not repeat them.
    """
    spec = job.spec
    base = df.drop(columns=[c for c in (job.output_columns or []) if c in df.columns])
    expected = (1 if spec["mode"] == "classify" else len(spec["fields"])) + 4
    names = (
        list(job.output_columns)
        if job.output_columns and len(job.output_columns) == expected
        else core.output_columns(spec, [str(c) for c in base.columns])
    )
    out = base.copy()
    n = len(out)
    finals = [core.final_values(spec, results[i], reviews.get(i)) for i in range(n)]
    if spec["mode"] == "classify":
        out[names[0]] = [_cell(finals[i].get("label")) for i in range(n)]
    else:
        for f, name in zip(spec["fields"], names, strict=False):
            out[name] = [_cell(finals[i].get(f["name"])) for i in range(n)]
    bands = [results[i].band for i in range(n)]
    out[names[-4]] = ["" if b == "none" else b for b in bands]
    out[names[-3]] = ["; ".join(results[i].reasons) for i in range(n)]
    out[names[-2]] = ["true" if i in reviews else "false" for i in range(n)]
    und: list[str] = []
    for i in range(n):
        flag = results[i].undetermined
        rv = reviews.get(i)
        if rv and rv.get("verdict") == "incorrect":
            flag = all(v is None for v in finals[i].values())
        und.append("true" if flag else "false")
    out[names[-1]] = und
    return out, names


def parse_reviews(job: LLMExtractJob) -> dict[int, dict[str, Any]]:
    return {int(k): v for k, v in (job.reviews or {}).items()}


def parse_results(job: LLMExtractJob) -> dict[int, core.RowResult]:
    return {int(k): core.RowResult.from_json(v) for k, v in (job.results or {}).items()}


def _finish(
    session: Session, job: LLMExtractJob, ds: DataSource, df: Any, results: dict[int, core.RowResult]
) -> str:
    out, names = output_frame(job, df, results, parse_reviews(job))
    try:
        snap = _write_version(session, ds, job.user_id, out)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - plan limits, storage: one coded failure
        session.rollback()
        _log.warning("extract job %s: output failed (%s)", job.id, type(exc).__name__)
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "extract_output_failed",
            "the new dataset version could not be saved",
        ) from exc
    _set(
        session,
        job.id,
        ("running",),
        status="succeeded",
        stop_reason=None,
        error_code=None,
        output_dataset_id=snap.id,
        output_columns=names,
        finished_at=datetime.now(UTC),
    )
    return "succeeded"


def _write_version(
    session: Session, ds: DataSource, user_id: str, frame: Any, trigger: str = "llm_extract"
) -> Dataset:
    """Store ``frame`` as the next version of the data source (same steps as a refresh)."""
    from pycaret_server import data_refresh as dr
    from pycaret_server.api.data_sources import _store_upload, invalidate_profile_cache
    from pycaret_server.datasources.csv_text import csv_summary
    from pycaret_server.datasources.uploads import upload_key, upload_uri

    prior = dr.active_snapshot(session, ds)
    if prior is None and ds.kind in dr._UPLOAD_KINDS:  # noqa: SLF001
        prior = dr._register_stored_upload(session, ds, None, 1, user_id, "create").dataset  # noqa: SLF001
    last = session.scalars(
        select(Dataset).where(Dataset.data_source_id == ds.id).order_by(Dataset.version.desc())
    ).first()
    version = (last.version + 1) if last else 1
    with tempfile.TemporaryDirectory(prefix="llmx-") as tmp:
        target = Path(tmp) / f"{uuid.uuid4()}.csv"
        frame.to_csv(target, index=False, encoding="utf-8")
        h = hashlib.sha256(target.read_bytes()).hexdigest()
        _names, rows = csv_summary(target)
        size = target.stat().st_size
        columns, sample_rows = dr._describe(target, rows)  # noqa: SLF001
        dr._check_limits(session, ds, size=size, rows=rows, columns=len(_names))  # noqa: SLF001
        uri = _store_upload(upload_key(ds.workspace_id, str(uuid.uuid4()), ".csv"), target)
    if ds.kind in dr._UPLOAD_KINDS and prior is not None and not prior.snapshot_uri:  # noqa: SLF001
        prior.snapshot_uri = upload_uri(ds.config)
    changes = dr.diff_schemas((prior.schema_json or {}).get("columns") if prior else None, columns)
    snap = Dataset(
        workspace_id=ds.workspace_id,
        data_source_id=ds.id,
        version=version,
        name=ds.name,
        schema_json={"columns": columns, "sample_rows": sample_rows},
        row_count=rows,
        byte_count=size,
        snapshot_uri=uri,
        content_hash=h,
        schema_changes=changes or None,
        trigger=trigger,
        status="active",
        created_by=user_id,
    )
    session.add(snap)
    session.flush()
    dr._activate(ds, snap, size=size)  # noqa: SLF001
    invalidate_profile_cache(ds.id)
    session.flush()
    dr.prune_snapshots(session, ds, dr.DEFAULT_KEEP)
    session.commit()
    session.refresh(snap)
    return snap


# ------------------------------------------------------------------- review


def row_texts(db: Session, job: LLMExtractJob, rows: list[int], cap: int = 400) -> dict[int, str | None]:
    """The text of ``rows`` as the reviewer should read it (``None`` when the data changed shape)."""
    ds = db.get(DataSource, job.data_source_id)
    if ds is None:
        return dict.fromkeys(rows)
    try:
        df = read_frame(source_bytes(db, ds))
    except ApiError:
        return dict.fromkeys(rows)
    col = job.spec.get("text_column")
    if len(df) != job.total_rows or col not in df.columns:
        return dict.fromkeys(rows)
    out: dict[int, str | None] = {}
    for i in rows:
        text, _cut = core.prepare_cell(df[col].iloc[i], {"mask_pii": False}, cap)
        out[i] = text
    return out


def calibration_of(job: LLMExtractJob) -> dict[str, Any]:
    return core.calibration(parse_results(job), parse_reviews(job))


def export_csv(db: Session, job: LLMExtractJob) -> str:
    """The data plus answers, confidence band, reasons and reviewed flag, with corrections applied."""
    ds = db.get(DataSource, job.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    df = read_frame(source_bytes(db, ds))
    results = parse_results(job)
    if len(df) != job.total_rows or len(results) != job.total_rows:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "extract_export_unavailable",
            "the data changed or the job is not finished, so it cannot be exported",
        )
    out, _names = output_frame(job, df, results, parse_reviews(job))
    return out.to_csv(index=False)
