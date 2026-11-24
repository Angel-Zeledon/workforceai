"""Download many models of a run at once.

  GET  /runs/{run_id}/models/download[?trial_id=...&trial_id=...]

One zip with the picked models (all of them without ``trial_id``), streamed
while it is built so no model is held in memory: ``models/*.pkl``,
``metrics.csv`` (every model of the run, whether its file is included and why
not) and a ``README.md`` in the caller's language. Same rule as the single
download: ``viewer`` on the run's project.
"""

from __future__ import annotations

import csv
import io
import logging
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Annotated, Any, BinaryIO

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_run_role
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Experiment, Run, Trial, get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.storage import get_object_store

_log = logging.getLogger(__name__)

router = APIRouter(tags=["runs"])

_CHUNK = 1024 * 1024
#: Models one archive may hold (a run trains far fewer).
MAX_ARCHIVE_MODELS = 200
#: Packages whose version decides whether a pickle loads.
_PINNED = ("numpy", "pandas", "scikit-learn", "joblib", "cloudpickle", "pycaret")


@dataclass
class _Entry:
    trial: Trial
    #: Path inside the archive, or ``None`` when the file is not included.
    arcname: str | None
    #: Why it is not included (key of the README texts).
    reason: str | None = None


def _safe(text: str, fallback: str = "model") -> str:
    # ASCII only: the name also goes in a response header.
    out = "".join(c if (c.isascii() and c.isalnum()) or c in "-_" else "_" for c in text).strip("_")
    return out[:60] or fallback


def _cell(value: Any) -> Any:
    """Spreadsheet programs run cells that start with these as formulas."""
    if isinstance(value, str) and value and value[0] in "=+-@\t\r":
        return f"'{value}"
    return value


def _entries(trials: list[Trial], picked: set[str] | None) -> list[_Entry]:
    store = get_object_store()
    used: set[str] = set()
    out: list[_Entry] = []
    for i, t in enumerate(trials, start=1):
        if picked is not None and t.id not in picked:
            out.append(_Entry(t, None, "not_picked"))
        elif t.status != "succeeded":
            out.append(_Entry(t, None, t.status))
        elif not t.stored_path or not store.exists(t.stored_path):
            out.append(_Entry(t, None, "missing"))
        else:
            stem = "baseline" if t.is_baseline else _safe(t.name or t.model_id)
            name = f"models/{i:02d}_{stem}.pkl"
            while name in used:
                name = f"models/{i:02d}_{stem}_{t.id[:8]}.pkl"
            used.add(name)
            out.append(_Entry(t, name))
    return out


def _metrics_csv(entries: list[_Entry]) -> str:
    keys: list[str] = []
    for e in entries:
        keys.extend(k for k in (e.trial.metrics or {}) if k not in keys)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(
        ["file", "model", "model_id", "rank", "best", "baseline", "status"]
        + [_cell(k) for k in keys]
        + ["training_seconds", "size_bytes", "sha256", "trial_id", "not_included_because"]
    )
    for e in entries:
        t = e.trial
        seconds = None if t.duration_ms is None else round(t.duration_ms / 1000, 3)
        metrics = t.metrics or {}
        w.writerow(
            [
                e.arcname or "",
                _cell(t.name or t.model_id),
                _cell(t.model_id),
                "" if t.rank is None else t.rank,
                "yes" if t.is_best else "",
                "yes" if t.is_baseline else "",
                t.status,
            ]
            + [_cell(metrics.get(k, "")) for k in keys]
            + [
                "" if seconds is None else seconds,
                "" if t.size_bytes is None else t.size_bytes,
                t.sha256 or "",
                t.id,
                "" if e.arcname else e.reason,
            ]
        )
    return buf.getvalue()


def _requirements() -> str:
    lines = []
    for dist in _PINNED:
        try:
            lines.append(f"{dist}=={version(dist)}")
        except PackageNotFoundError:
            continue
    return "\n".join(lines) + "\n"


_TEXT = {
    "en": {
        "title": "Models of {name}",
        "run": "Run `{run}`, {count} of {total} models included.",
        "use": "Use a model",
        "use_body": "Install the versions in `requirements.txt` (the ones of the server that made "
        "this file), then:",
        "comment": "a table with the same columns used for training, without the target",
        "trust": "Only load files you trust: a pickle can run code when it is opened.",
        "files": "Files",
        "metrics": "`metrics.csv` has every model of the run with its metrics, size and checksum.",
        "best": "best",
        "baseline": "baseline",
        "missing_title": "Not included",
        "failed": "its training failed",
        "cancelled": "its training was cancelled",
        "queued": "it has not been trained yet",
        "running": "it is still training",
        "missing": "its file is not stored (older runs, or removed)",
    },
    "es": {
        "title": "Modelos de {name}",
        "run": "Ejecución `{run}`, {count} de {total} modelos incluidos.",
        "use": "Usar un modelo",
        "use_body": "Instala las versiones de `requirements.txt` (las del servidor que creó este "
        "archivo) y luego:",
        "comment": "una tabla con las mismas columnas del entrenamiento, sin la columna objetivo",
        "trust": "Abre solo archivos en los que confíes: un pickle puede ejecutar código al abrirse.",
        "files": "Archivos",
        "metrics": "`metrics.csv` tiene todos los modelos de la ejecución con sus métricas, tamaño "
        "y suma de verificación.",
        "best": "mejor",
        "baseline": "referencia",
        "missing_title": "No incluidos",
        "failed": "su entrenamiento falló",
        "cancelled": "su entrenamiento se canceló",
        "queued": "todavía no se ha entrenado",
        "running": "todavía se está entrenando",
        "missing": "su archivo no está guardado (ejecuciones antiguas, o eliminado)",
    },
}


def _readme(name: str, run: Run, entries: list[_Entry], lang: str) -> str:
    tx = _TEXT["es" if lang.startswith("es") else "en"]
    included = [e for e in entries if e.arcname]
    example = included[0].arcname
    lines = [
        f"# {tx['title'].format(name=name)}",
        "",
        tx["run"].format(run=run.id, count=len(included), total=len(entries)),
        "",
        f"## {tx['use']}",
        "",
        tx["use_body"],
        "",
        "```python",
        "import joblib",
        f'model = joblib.load("{example}")',
        f"model.predict(X)  # {tx['comment']}",
        "```",
        "",
        tx["trust"],
        "",
        f"## {tx['files']}",
        "",
    ]
    for e in included:
        tags = [
            tx[k] for k, on in (("best", e.trial.is_best), ("baseline", e.trial.is_baseline)) if on
        ]
        tag = f" ({', '.join(tags)})" if tags else ""
        lines.append(f"- `{e.arcname}`: {e.trial.name or e.trial.model_id}{tag}")
    lines += ["", tx["metrics"]]
    left_out = [e for e in entries if not e.arcname and e.reason != "not_picked"]
    if left_out:
        lines += ["", f"## {tx['missing_title']}", ""]
        for e in left_out:
            why = tx.get(e.reason or "", tx["missing"])
            lines.append(f"- {e.trial.name or e.trial.model_id}: {why}")
    return "\n".join(lines) + "\n"


class _Sink(io.RawIOBase):
    """Write-only buffer the zip writer fills and the response drains."""

    def __init__(self) -> None:
        self._parts: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        blob = bytes(data)
        self._parts.append(blob)
        return len(blob)

    def drain(self) -> bytes:
        out = b"".join(self._parts)
        self._parts.clear()
        return out


def _stream_zip(texts: dict[str, str], files: list[tuple[str, str, int]]) -> Iterator[bytes]:
    """The archive in chunks, one model file after another."""
    store = get_object_store()
    sink = _Sink()
    # Deflate rather than store (some readers cannot skip a streamed stored
    # entry), at the cheapest level: pickles barely shrink.
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=1) as zf:
        for name, text in texts.items():
            zf.writestr(name, text)
        yield sink.drain()
        for arcname, uri, size in files:
            src: BinaryIO = store.open(uri)
            try:
                with zf.open(arcname, "w", force_zip64=size >= 2**30) as dst:
                    while chunk := src.read(_CHUNK):
                        dst.write(chunk)
                        yield sink.drain()
            finally:
                src.close()
            yield sink.drain()
    yield sink.drain()


@router.get("/runs/{run_id}/models/download")
def download_models(
    run_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    trial_id: Annotated[list[str] | None, Query(max_length=MAX_ARCHIVE_MODELS)] = None,
) -> StreamingResponse:
    """Zip of the picked models of a run (all of them without ``trial_id``)."""
    run, experiment, _project = require_run_role(db, user, run_id, "viewer")
    settings = get_settings()
    # Each archive costs a CPU core while it lasts.
    enforce_limit(
        request,
        "models-archive",
        user.id,
        settings.rate_limit_models_archive_user,
        settings.rate_limit_models_archive_window_seconds,
    )
    trials = list(
        db.scalars(
            select(Trial)
            .where(Trial.run_id == run_id)
            .order_by(Trial.is_baseline, Trial.rank.asc().nulls_last(), Trial.created_at, Trial.id)
        ).all()
    )
    picked = set(trial_id) if trial_id else None
    if picked is not None and not picked <= {t.id for t in trials}:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found", "trial not found")
    entries = _entries(trials, picked)
    files = [(e.arcname, e.trial) for e in entries if e.arcname]
    if not files:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "run_has_no_model_files",
            "none of these models has a stored file to download",
        )
    store = get_object_store()
    sized = [
        (name, t.stored_path or "", t.size_bytes or store.size(t.stored_path or "") or 0)
        for name, t in files
    ]
    total = sum(size for _n, _u, size in sized)
    limit = settings.model_archive_max_bytes
    if total > limit or len(files) > MAX_ARCHIVE_MODELS:
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "model_archive_too_large",
            f"the models add up to {total // 1024**2} MB; the limit per download is "
            f"{limit // 1024**2} MB",
            size_mb=total // 1024**2,
            limit_mb=limit // 1024**2,
        )
    name = _experiment_name(experiment)
    texts = {
        "README.md": _readme(name, run, entries, request_language(request) or "en"),
        "metrics.csv": _metrics_csv(entries),
        "requirements.txt": _requirements(),
    }
    filename = f"{_safe(name, 'models')}_run-{run.id[:8]}_models.zip"
    # Everything left is plain values: the connection must not stay out of the
    # pool for a download that can take minutes.
    db.close()
    return StreamingResponse(
        _stream_zip(texts, sized),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            # Not the archive's exact size (headers come on top): for progress only.
            "X-Content-Estimate": str(total),
            "Cache-Control": "no-store",
        },
    )


def _experiment_name(experiment: Experiment) -> str:
    return experiment.name.removeprefix("pipeline-studio:")
