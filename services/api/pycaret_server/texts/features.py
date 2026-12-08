"""Turn a text column of an uploaded CSV into a feature table (one row per text).

Runs in the worker (``Job.kind == "text_embed"``). The raw text is read through
the same authorised upload reader as every dataset, cleaned and cut, embedded in
a bounded child process (``service.EmbedChild``) and written as an ordinary
``csv_upload`` source: ``label, source_row, emb_0..``. The text itself is not
copied into the table; ``source_row`` points back at the CSV row so results can
show an excerpt while the source exists.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import shutil
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from pycaret_server.config import get_settings
from pycaret_server.images.features import _free_name, csv_safe, feature_columns
from pycaret_server.texts import service
from pycaret_server.texts.errors import TextError

_log = logging.getLogger(__name__)

LABEL_COLUMN = "label"
ROW_COLUMN = "source_row"
MIN_ROWS = 10
MIN_PER_CLASS = 5
MAX_LABEL_CHARS = 64
PROGRESS_EVERY_S = 2.0


def read_columns(
    data: bytes, text_column: str, target_column: str, nrows: int | None
) -> tuple[list[str], list[str], int]:
    """``(texts, labels, rows_read)`` of two columns as raw strings (no NaN conversion)."""
    import pandas as pd

    df = pd.read_csv(
        io.BytesIO(data),
        usecols=[text_column, target_column],
        dtype=str,
        keep_default_na=False,
        nrows=nrows,
    )
    return df[text_column].tolist(), df[target_column].tolist(), len(df)


def prepare_rows(
    texts: list[str], labels: list[str], *, max_chars: int, max_rows: int
) -> tuple[list[tuple[int, str, str]], dict[str, Any]]:
    """Clean and filter. Returns ``([(source_row, text, label)], stats)``.

    Raises a coded error when fewer than two classes (or too few rows) remain.
    """
    s = get_settings()
    stats: dict[str, Any] = {
        "rows_capped": len(texts) > max_rows,
        "skipped_empty": 0,
        "skipped_label": 0,
        "chars_truncated": 0,
        "dropped_classes": 0,
    }
    rows: list[tuple[int, str, str]] = []
    for i, (raw, lab) in enumerate(zip(texts[:max_rows], labels[:max_rows], strict=True)):
        text, cut = service.clean_text(raw, max_chars)
        label, _ = service.clean_text(lab, 10_000)
        if not text:
            stats["skipped_empty"] += 1
            continue
        if not label or len(label) > MAX_LABEL_CHARS:
            stats["skipped_label"] += 1
            continue
        stats["chars_truncated"] += int(cut)
        rows.append((i, text, label))
    counts: dict[str, int] = {}
    for _i, _t, lab in rows:
        counts[lab] = counts.get(lab, 0) + 1
    small = {c for c, n in counts.items() if n < MIN_PER_CLASS}
    if small and len(counts) - len(small) >= 2:
        rows = [r for r in rows if r[2] not in small]
        stats["dropped_classes"] = len(small)
        counts = {c: n for c, n in counts.items() if c not in small}
    if len(counts) > s.texts_max_classes:
        raise TextError(
            "text_too_many_classes",
            f"the label column has more than {s.texts_max_classes} classes",
            status=422,
            max=s.texts_max_classes,
        )
    if len(counts) < 2:
        raise TextError(
            "text_need_two_classes",
            "the label column needs at least two classes with several texts each",
            status=422,
            min_per_class=MIN_PER_CLASS,
        )
    if len(rows) < MIN_ROWS:
        raise TextError(
            "text_too_few_rows",
            "there are too few usable texts to train a classifier",
            status=422,
            min=MIN_ROWS,
        )
    stats["classes"] = dict(sorted(counts.items()))
    return rows, stats


def write_feature_csv(
    path: Path, rows: list[tuple[int, str, str]], vectors: np.ndarray, dim: int
) -> list[str]:
    cols = [LABEL_COLUMN, ROW_COLUMN, *feature_columns(dim)]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for (src, _t, lab), v in zip(rows, vectors, strict=True):
            w.writerow([csv_safe(lab), src, *(f"{x:.5g}" for x in v.tolist())])
    return cols


def run_text_job(session: Any, source_id: str, job_id: str) -> None:
    """Worker body: embed, write the CSV, register or refresh the features source."""
    from pycaret_server.billing.plans import _workspace_limits, check_dataset_upload
    from pycaret_server.datasources.csv_text import csv_summary
    from pycaret_server.datasources.uploads import read_upload_bytes, upload_key
    from pycaret_server.db import DataSource
    from pycaret_server.images.limits import workspace_caps
    from pycaret_server.storage import get_object_store

    ds = session.get(DataSource, source_id)
    if ds is None or ds.kind != "csv_upload":
        raise ValueError("text source not found")
    ws = ds.workspace_id
    cfg = dict(ds.config or {})
    prep0 = dict(cfg.get("text_prep") or {})
    text_col, target_col = str(prep0.get("text_column")), str(prep0.get("target"))
    s = get_settings()
    caps = workspace_caps(session, ws)
    max_rows = min(caps["max_images"], s.texts_max_rows)
    budget = caps["embed_seconds"]
    _plan, _limits = _workspace_limits(session, ws)
    last = 0.0

    def set_state(**state: Any) -> None:
        cur = dict(session.get(DataSource, source_id).config or {})  # type: ignore[union-attr]
        cur["text_prep"] = {
            **(cur.get("text_prep") or {}),
            **state,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        session.get(DataSource, source_id).config = cur  # type: ignore[union-attr]
        session.commit()

    def progress(done: int, total: int) -> None:
        nonlocal last
        now = time.monotonic()
        if now - last >= PROGRESS_EVERY_S:
            last = now
            set_state(done=done, total=total)

    set_state(status="running", job_id=job_id, started_at=datetime.now(UTC).isoformat(), error=None)
    child: service.EmbedChild | None = None
    try:
        data = read_upload_bytes(cfg, workspace_id=ws, db=session)
        try:
            texts, labels, _n = read_columns(data, text_col, target_col, max_rows + 1)
        except (ValueError, KeyError) as exc:
            raise TextError(
                "text_column_invalid", "the chosen columns are not in this file", status=422
            ) from exc
        del data
        rows, stats = prepare_rows(texts, labels, max_chars=s.texts_max_chars, max_rows=max_rows)
        del texts, labels
        uniq: dict[str, int] = {}
        for _i, t, _l in rows:
            uniq.setdefault(t, len(uniq))
        ordered = list(uniq)
        set_state(done=0, total=len(ordered))
        t0 = time.monotonic()
        child = service.EmbedChild(cpu_seconds=budget + 120)
        vecs, cut = service.embed_all(
            ordered,
            child,
            batch_size=s.texts_batch_size,
            deadline=t0 + budget,
            progress=progress,
        )
        seconds = time.monotonic() - t0
        info_model = child.info
        feat_matrix = vecs[[uniq[t] for _i, t, _l in rows]]
        staging = Path(tempfile.mkdtemp(prefix="pycaret-textfeat-"))
        try:
            target = staging / "features.csv"
            cols = write_feature_csv(target, rows, feat_matrix, info_model.dim)
            blob = target.read_bytes()
            check_dataset_upload(session, ws, len(blob))
            csv_summary(target)
            file_id = str(uuid.uuid4())
            with target.open("rb") as fh:
                uri = get_object_store().put_file(upload_key(ws, file_id, ".csv"), fh)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        info = {
            "source_id": ds.id,
            "text_column": text_col,
            "model_id": info_model.model_id,
            "model_sha256": info_model.sha256,
            "dim": info_model.dim,
            "max_tokens": s.texts_max_tokens,
            "max_chars": s.texts_max_chars,
            "classes": sorted(stats["classes"]),
            "target": LABEL_COLUMN,
        }
        feat_cfg = {
            "path": uri,
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size_bytes": len(blob),
            "rows": len(rows),
            "columns": cols,
            "source_format": "texts",
            "text_features": info,
            "uploaded_at": datetime.now(UTC).isoformat(),
        }
        feat_id = (cfg.get("text_prep") or {}).get("data_source_id")
        feat = session.get(DataSource, feat_id) if feat_id else None
        if feat is not None and feat.workspace_id == ws:
            old = (feat.config or {}).get("path")
            feat.config = feat_cfg
            session.commit()
            if old and old != uri:
                try:
                    get_object_store().delete(old)
                except Exception:  # noqa: BLE001
                    pass
        else:
            feat = DataSource(
                workspace_id=ws,
                name=_free_name(session, ws, f"{ds.name} (text features)"),
                kind="csv_upload",
                description=f"Text features of {ds.name}",
                config=feat_cfg,
                created_by=ds.created_by,
            )
            session.add(feat)
            session.commit()
        set_state(
            status="ready",
            data_source_id=feat.id,
            finished_at=datetime.now(UTC).isoformat(),
            model_id=info_model.model_id,
            dim=info_model.dim,
            done=len(ordered),
            total=len(ordered),
            rows=len(rows),
            unique_texts=len(ordered),
            tokens_truncated=int(cut),
            seconds=round(seconds, 2),
            texts_per_s=round(len(ordered) / seconds, 1) if seconds > 0 else None,
            max_tokens=s.texts_max_tokens,
            max_chars=s.texts_max_chars,
            **{k: v for k, v in stats.items() if k != "classes"},
            classes=stats["classes"],
        )
    except TextError as exc:
        session.rollback()
        set_state(status="failed", error={"code": exc.code, "message": exc.message, **exc.params})
        raise
    except Exception:
        # Members see a code and a fixed sentence; details stay in the log.
        _log.exception("preparing text source %s failed", source_id)
        session.rollback()
        set_state(
            status="failed",
            error={"code": "text_embed_failed", "message": "the texts could not be prepared"},
        )
        raise
    finally:
        if child is not None:
            child.close()
