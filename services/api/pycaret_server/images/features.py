"""Turn an image source into a feature table (one row per image).

Runs in the worker (``Job.kind == "image_embed"``). Vectors are cached per
image sha256 in one ``emb-<model8>.npz`` next to the manifest, checkpointed
while the job runs, so a job stopped by its time budget (or a crash) resumes
where it was. Memory is one batch of decoded images plus the vectors.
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
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from pycaret_server.config import get_settings
from pycaret_server.images import store
from pycaret_server.images.embedder import Embedder, decode_jpeg, get_embedder
from pycaret_server.images.errors import ImageError

_log = logging.getLogger(__name__)

CHECKPOINT_EVERY = 400
PROGRESS_EVERY_S = 2.0
LABEL_COLUMN = "label"
SHA_COLUMN = "image_sha256"


def csv_safe(value: str) -> str:
    """A label as it is written to the features CSV: formula starters are quoted.

    A class named ``=HYPERLINK(...)`` would run when someone opens a download of
    the table in a spreadsheet; a leading apostrophe makes it plain text.
    """
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def feature_columns(dim: int) -> list[str]:
    return [f"emb_{i}" for i in range(dim)]


def _load_cache(base: str, model_id: str) -> dict[str, np.ndarray]:
    from pycaret_server.storage import get_object_store

    uri = f"{base}/emb-{model_id[-8:]}.npz"
    try:
        st = get_object_store()
        if not st.exists(uri):
            return {}
        with np.load(io.BytesIO(st.get_bytes(uri)), allow_pickle=False) as z:
            return {str(s): v for s, v in zip(z["shas"], z["vecs"], strict=True)}
    except Exception:  # noqa: BLE001 - a bad cache is just a cold cache
        _log.warning("embedding cache unreadable at %s", uri, exc_info=True)
        return {}


def _save_cache(base: str, model_id: str, cache: dict[str, np.ndarray]) -> None:
    from pycaret_server.storage import get_object_store

    if not cache:
        return
    shas = np.array(list(cache), dtype="U64")
    vecs = np.stack([cache[s] for s in shas]).astype(np.float32)
    buf = io.BytesIO()
    np.savez(buf, shas=shas, vecs=vecs)
    key = store.source_key_from_base(base, f"emb-{model_id[-8:]}.npz")
    get_object_store().put_bytes(key, buf.getvalue())


def embed_source(
    base: str,
    manifest: dict[str, Any],
    *,
    embedder: Embedder | None = None,
    deadline: float | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    """Vectors for every image of ``manifest``; returns ``(vectors, stats)``.

    ``deadline`` is a ``time.monotonic()`` value; past it the cache is saved and
    ``image_embed_time_budget`` raised.
    """
    emb = embedder or get_embedder()
    bs = get_settings().images_batch_size
    images = manifest["images"]
    cache = _load_cache(base, emb.info.model_id)
    todo = [i["sha256"] for i in images if i["sha256"] not in cache]
    cached = len(images) - len(todo)
    t0 = time.monotonic()
    last_report = 0.0
    last_ckpt = 0
    done = 0
    skipped = 0

    def report(force: bool = False) -> None:
        nonlocal last_report
        now = time.monotonic()
        if progress and (force or now - last_report >= PROGRESS_EVERY_S):
            last_report = now
            el = max(now - t0, 1e-6)
            progress(
                {
                    "done": cached + done,
                    "total": len(images),
                    "cached": cached,
                    "images_per_s": round(done / el, 2) if done else None,
                }
            )

    report(force=True)
    for start in range(0, len(todo), bs):
        if deadline is not None and time.monotonic() > deadline:
            _save_cache(base, emb.info.model_id, cache)
            raise ImageError(
                "image_embed_time_budget",
                "preparing the images used up the time of this plan; run it again to continue "
                "where it stopped",
                status=408,
                done=cached + done,
                total=len(images),
            )
        chunk = todo[start : start + bs]
        arrays: list[np.ndarray] = []
        ok: list[str] = []
        for sha in chunk:
            try:
                arrays.append(decode_jpeg(store.read_image(base, sha)))
                ok.append(sha)
            except Exception:  # noqa: BLE001 - one bad file never sinks the job
                skipped += 1
                _log.warning("image %s skipped while embedding", sha[:12], exc_info=True)
        if arrays:
            vecs = emb.embed_arrays(np.stack(arrays))
            for sha, v in zip(ok, vecs, strict=True):
                cache[sha] = v
            done += len(ok)
        if done - last_ckpt >= CHECKPOINT_EVERY:
            _save_cache(base, emb.info.model_id, cache)
            last_ckpt = done
        report()
    if done:
        _save_cache(base, emb.info.model_id, cache)
    report(force=True)
    elapsed = time.monotonic() - t0
    return cache, {
        "embedded": done,
        "cached": cached,
        "skipped": skipped,
        "seconds": round(elapsed, 2),
        "images_per_s": round(done / elapsed, 2) if done and elapsed > 0 else None,
    }


def write_feature_csv(
    path: Path, manifest: dict[str, Any], vectors: dict[str, np.ndarray], dim: int
) -> tuple[int, list[str]]:
    """``label, image_sha256, emb_0..`` one row per embedded image."""
    cols = [LABEL_COLUMN, SHA_COLUMN, *feature_columns(dim)]
    rows = 0
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for img in manifest["images"]:
            v = vectors.get(img["sha256"])
            if v is None:
                continue
            w.writerow([csv_safe(img["label"]), img["sha256"], *(f"{x:.5g}" for x in v.tolist())])
            rows += 1
    return rows, cols


def run_embedding_job(session: Any, source_id: str, job_id: str) -> None:
    """Worker body: embed, write the CSV, register or refresh the features source."""
    from pycaret_server.billing.plans import _workspace_limits, check_dataset_upload
    from pycaret_server.datasources.csv_text import csv_summary
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.db import DataSource
    from pycaret_server.storage import get_object_store

    ds = session.get(DataSource, source_id)
    if ds is None or ds.kind != "images":
        raise ValueError("image source not found")
    ws = ds.workspace_id
    cfg = dict(ds.config or {})
    s = get_settings()
    _plan, limits = _workspace_limits(session, ws)
    budget = (limits.max_embed_seconds if limits else None) or s.images_max_embed_seconds
    base = store.base_uri(cfg, ws, ds.id)
    manifest = store.read_manifest(cfg, ws, ds.id)
    emb = get_embedder()

    def set_state(**state: Any) -> None:
        cur = dict(session.get(DataSource, source_id).config or {})  # type: ignore[union-attr]
        cur["features"] = {
            **(cur.get("features") or {}),
            **state,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        session.get(DataSource, source_id).config = cur  # type: ignore[union-attr]
        session.commit()

    set_state(status="running", job_id=job_id, started_at=datetime.now(UTC).isoformat(), error=None)
    try:
        vectors, stats = embed_source(
            base,
            manifest,
            embedder=emb,
            deadline=time.monotonic() + budget,
            progress=lambda p: set_state(**p),
        )
        staging = Path(tempfile.mkdtemp(prefix="pycaret-feat-"))
        try:
            target = staging / "features.csv"
            rows, cols = write_feature_csv(target, manifest, vectors, emb.info.dim)
            if rows < 2:
                raise ImageError("image_embed_failed", "no image could be read", status=422)
            data = target.read_bytes()
            check_dataset_upload(session, ws, len(data))
            csv_summary(target)
            file_id = str(uuid.uuid4())
            with target.open("rb") as fh:
                uri = get_object_store().put_file(upload_key(ws, file_id, ".csv"), fh)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        info = {
            "source_id": ds.id,
            "model_id": emb.info.model_id,
            "model_sha256": emb.info.sha256,
            "dim": emb.info.dim,
            "classes": sorted(csv_safe(c) for c in manifest.get("classes", {})),
            "target": LABEL_COLUMN,
        }
        feat_cfg = {
            "path": uri,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data),
            "rows": rows,
            "columns": cols,
            "source_format": "images",
            "image_features": info,
            "uploaded_at": datetime.now(UTC).isoformat(),
        }
        feat_id = (cfg.get("features") or {}).get("data_source_id")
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
                name=_free_name(session, ws, f"{ds.name} (features)"),
                kind="csv_upload",
                description=f"Image features of {ds.name}",
                config=feat_cfg,
                created_by=ds.created_by,
            )
            session.add(feat)
            session.commit()
        set_state(
            status="ready",
            data_source_id=feat.id,
            finished_at=datetime.now(UTC).isoformat(),
            model_id=emb.info.model_id,
            dim=emb.info.dim,
            **stats,
        )
    except ImageError as exc:
        session.rollback()
        set_state(status="failed", error={"code": exc.code, "message": exc.message, **exc.params})
        raise
    except Exception:
        # Members see a code and a fixed sentence; the detail (paths, bucket and
        # endpoint names, library messages) stays in the server log.
        _log.exception("preparing image source %s failed", source_id)
        session.rollback()
        set_state(
            status="failed",
            error={"code": "image_embed_failed", "message": "the photos could not be prepared"},
        )
        raise


def _free_name(session: Any, workspace_id: str, name: str) -> str:
    from sqlalchemy import select

    from pycaret_server.db import DataSource

    taken = set(
        session.scalars(select(DataSource.name).where(DataSource.workspace_id == workspace_id))
    )
    if name[:128] not in taken:
        return name[:128]
    for n in range(2, 1000):
        cand = f"{name[:118]} ({n})"
        if cand not in taken:
            return cand
    return f"{name[:100]}-{uuid.uuid4().hex[:8]}"
