"""Bring runs in from another tracking server or from exported files (background jobs).

The source server is read through its public REST API with our own small client:

* experiments (``experiments/search``), runs (``runs/search``), metric history
  (``metrics/get-history``), artifact listing and download (``artifacts/list`` and
  ``get-artifact``), registered models and versions (``registered-models/search``,
  ``model-versions/search``).
* The client is guarded like every outbound call to a user-chosen address (see
  ``security/egress``): http / https only, private, loopback and link-local addresses
  refused unless ``tracking_import_allow_private``, no redirects, request timeout,
  response size caps.
* A token or password is used for the job only (in memory, handed to the thread); it is
  never written to the database, the job options or a log line.
* Model versions are recorded as registry versions that are NOT deployable: only the
  metadata and the source address are kept, no model bytes are downloaded or loaded.

Tests replace :data:`client_factory` to serve a fake server through ``httpx.MockTransport``
and set :data:`RUN_INLINE` to run the job inside the request.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import mimetypes
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy import select

from pycaret_server.config import get_settings
from pycaret_server.db import (
    Experiment,
    TrackingFile,
    TrackingImport,
    TrackingRun,
    User,
)
from pycaret_server.db import session as session_mod
from pycaret_server.errors import ApiError
from pycaret_server.tracking import import_wandb
from pycaret_server.tracking import service as svc

log = logging.getLogger(__name__)

MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_JOB_SECONDS = 3600
MAX_EXPERIMENTS = 500
MAX_MODELS = 200
MAX_VERSIONS_PER_MODEL = 50
MAX_DEPTH = 8
PAGE = 200
#: Run the job inside the request (tests).
RUN_INLINE = False
_RETRY = {429, 502, 503, 504}
_SPECIAL_TAGS = {"mlflow.runName", "mlflow.note.content", "mlflow.parentRunId", "mlflow.log-model.history"}
_MLFLOW_STATUS = {"FINISHED": "succeeded", "FAILED": "failed", "KILLED": "cancelled"}
_sleep = time.sleep


class ImportSourceError(Exception):
    """The source server could not be read. The text is ours (never the server's)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class _Stop(Exception):
    """A workspace limit was reached: stop importing, keep what is there."""


def make_http_client(timeout: float) -> Any:
    """An ``httpx.Client`` that refuses private destinations (unless the operator allows them)."""
    from pycaret_server.security.egress import EgressPolicy, guarded_http_client

    s = get_settings()
    policy = EgressPolicy.from_settings(s.tracking_import_allow_private, s.egress_allowed_hosts)
    return guarded_http_client(policy, timeout=timeout, follow_redirects=False)


#: Replaced in tests; called as ``client_factory(timeout_seconds)``.
client_factory: Callable[[float], Any] = make_http_client


# ----------------------------------------------------------------- source URL


def clean_source_url(url: str) -> tuple[str, str]:
    """``(base to call, text to show)`` for a server address, or a coded 422.

    The shown text has no credentials, query or fragment.
    """
    from pycaret_server.security.egress import EgressBlockedError, EgressPolicy, check_url

    def bad(reason: str) -> ApiError:
        return ApiError(
            422,
            "tracking_import_url_invalid",
            f"the server address cannot be used: {reason}",
            reason=reason,
        )

    raw = str(url or "").strip()
    if len(raw) > 1000 or any(ord(c) < 32 for c in raw):
        raise bad("it is too long or has control characters")
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise bad("use a full http or https address")
    if parts.username or parts.password:
        raise bad("put the credentials in the token field, not in the address")
    try:
        parts.port  # noqa: B018 - validates the port
    except ValueError as exc:
        raise bad("the port is not valid") from exc
    path = parts.path.rstrip("/")
    for tail in ("/api/2.0/mlflow", "/api/2.0"):
        if path.endswith(tail):
            path = path[: -len(tail)]
    base = urlunsplit((parts.scheme.lower(), parts.netloc, path, "", ""))
    s = get_settings()
    policy = EgressPolicy.from_settings(s.tracking_import_allow_private, s.egress_allowed_hosts)
    try:
        check_url(base, policy=policy)
    except EgressBlockedError as exc:
        raise ApiError(
            422,
            "tracking_import_url_blocked",
            "the server is not allowed to connect to that address",
        ) from exc
    except OSError as exc:
        raise ApiError(
            422,
            "tracking_import_url_unreachable",
            "the address could not be resolved",
        ) from exc
    return base, base


# ------------------------------------------------------------------ client


class Source:
    """Read-only REST client of the source server."""

    def __init__(
        self,
        base: str,
        *,
        token: str | None = None,
        username: str | None = None,
        password: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base = base.rstrip("/")
        self.api = self.base + "/api/2.0/mlflow"
        self.headers = {"Accept": "application/json", "User-Agent": "mymlflow-import"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        elif username:
            raw = f"{username}:{password or ''}".encode()
            self.headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
        self.http = client_factory(timeout)
        self.deadline = time.monotonic() + MAX_JOB_SECONDS

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.http.close()

    def _open(self, method: str, url: str, params: dict[str, Any] | None, body: Any, attempts: int = 3):  # noqa: ANN202
        """A streamed response context for a request; retries throttling and 5xx answers."""
        from pycaret_server.security.egress import EgressBlockedError

        last = 0
        for attempt in range(attempts):
            if time.monotonic() > self.deadline:
                raise ImportSourceError("the import ran out of time")
            try:
                cm = self.http.stream(
                    method, url, params=params, json=body if method != "GET" else None, headers=self.headers
                )
                r = cm.__enter__()
            except EgressBlockedError as exc:
                raise ImportSourceError("the server is not allowed to connect to that address") from exc
            except httpx.HTTPError as exc:
                raise ImportSourceError(f"the source server could not be reached ({type(exc).__name__})") from exc
            if r.status_code in _RETRY and attempt < attempts - 1:
                last = r.status_code
                cm.__exit__(None, None, None)
                _sleep(0.2 * (attempt + 1))
                continue
            return cm, r
        raise ImportSourceError(f"the source server answered {last}", last)

    def _json(self, method: str, path: str, params: dict[str, Any] | None = None, body: Any = None) -> dict[str, Any]:
        cm, r = self._open(method, self.api + path, params, body)
        try:
            if 300 <= r.status_code < 400:
                raise ImportSourceError("the source server redirected the request, which is not followed", r.status_code)
            if r.status_code == 401 or r.status_code == 403:
                raise ImportSourceError("the source server refused the credentials", r.status_code)
            if r.status_code >= 400:
                raise ImportSourceError(f"the source server answered {r.status_code}", r.status_code)
            declared = r.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > MAX_JSON_BYTES:
                raise ImportSourceError("an answer of the source server is too large")
            chunks: list[bytes] = []
            size = 0
            for chunk in r.iter_bytes():
                size += len(chunk)
                if size > MAX_JSON_BYTES:
                    raise ImportSourceError("an answer of the source server is too large")
                chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise ImportSourceError(f"the source server could not be read ({type(exc).__name__})") from exc
        finally:
            cm.__exit__(None, None, None)
        try:
            data = json.loads(b"".join(chunks) or b"{}")
        except ValueError as exc:
            raise ImportSourceError("the address did not answer like a tracking server") from exc
        if not isinstance(data, dict):
            raise ImportSourceError("the address did not answer like a tracking server")
        return data

    def _pages(self, method: str, path: str, key: str, params: dict[str, Any], body_mode: bool = False) -> Iterator[dict[str, Any]]:
        token: str | None = None
        for _ in range(10_000):
            payload = dict(params)
            if token:
                payload["page_token"] = token
            data = (
                self._json("POST", path, body=payload)
                if body_mode
                else self._json(method, path, params=payload)
            )
            items = data.get(key) or []
            if not isinstance(items, list):
                raise ImportSourceError("the address did not answer like a tracking server")
            for item in items:
                if isinstance(item, dict):
                    yield item
            token = data.get("next_page_token") or None
            if not token or not items:
                return

    # -- reads

    def experiments(self) -> Iterator[dict[str, Any]]:
        try:
            yield from self._pages("POST", "/experiments/search", "experiments", {"max_results": 1000, "view_type": "ACTIVE_ONLY"}, body_mode=True)
        except ImportSourceError as exc:
            if exc.status_code not in (404, 405):
                raise
            yield from self._json("GET", "/experiments/list", params={"view_type": "ACTIVE_ONLY"}).get("experiments") or []

    def runs(self, experiment_id: str, limit: int = PAGE) -> Iterator[dict[str, Any]]:
        yield from self._pages(
            "POST",
            "/runs/search",
            "runs",
            {
                "experiment_ids": [experiment_id],
                "max_results": limit,
                "run_view_type": "ACTIVE_ONLY",
                "order_by": ["attributes.start_time ASC"],
            },
            body_mode=True,
        )

    def history(self, run_id: str, key: str, max_points: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in self._pages("GET", "/metrics/get-history", "metrics", {"run_id": run_id, "metric_key": key, "max_results": 25000}):
            out.append(p)
            if len(out) >= max_points:
                break
        return out

    def artifacts(self, run_id: str, path: str = "") -> Iterator[dict[str, Any]]:
        params: dict[str, Any] = {"run_id": run_id}
        if path:
            params["path"] = path
        yield from self._pages("GET", "/artifacts/list", "files", params)

    def registered_models(self) -> Iterator[dict[str, Any]]:
        yield from self._pages("GET", "/registered-models/search", "registered_models", {"max_results": 100})

    def model_versions(self, name: str) -> Iterator[dict[str, Any]]:
        quoted = name.replace("\\", "\\\\").replace("'", "\\'")
        yield from self._pages("GET", "/model-versions/search", "model_versions", {"filter": f"name='{quoted}'", "max_results": 100})

    def download(self, run_id: str, path: str, artifact_uri: str | None, cap: int) -> tuple[Any, int, str] | None:
        """Spool one artifact to a temp file. ``None`` when it is larger than ``cap``.

        Returns ``(file, size, sha256)`` (the file is positioned at 0; the caller closes it).
        """
        urls: list[tuple[str, dict[str, Any] | None]] = [
            (self.base + "/get-artifact", {"run_id": run_id, "path": path})
        ]
        if artifact_uri and artifact_uri.startswith("mlflow-artifacts:/"):
            rel = artifact_uri[len("mlflow-artifacts:/") :].strip("/")
            urls.append((f"{self.base}/api/2.0/mlflow-artifacts/artifacts/{rel}/{path}", None))
        last: ImportSourceError | None = None
        for url, params in urls:
            cm, r = self._open("GET", url, params, None)
            tmp = tempfile.TemporaryFile()
            try:
                if r.status_code >= 300:
                    last = ImportSourceError(f"the source server answered {r.status_code}", r.status_code)
                    tmp.close()
                    continue
                declared = r.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > cap:
                    tmp.close()
                    return None
                sha = hashlib.sha256()
                size = 0
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > cap:
                        tmp.close()
                        return None
                    sha.update(chunk)
                    tmp.write(chunk)
                tmp.seek(0)
                return tmp, size, sha.hexdigest()
            except httpx.HTTPError as exc:
                tmp.close()
                last = ImportSourceError(f"a file could not be downloaded ({type(exc).__name__})")
            except BaseException:
                tmp.close()
                raise
            finally:
                cm.__exit__(None, None, None)
        raise last or ImportSourceError("a file could not be downloaded")


# --------------------------------------------------------------- job helpers


def _kv(items: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(items, dict):
        return dict(items)
    for it in items or []:
        if isinstance(it, dict) and isinstance(it.get("key"), str):
            out[it["key"]] = it.get("value")
    return out


def _int(value: Any) -> int | None:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _json_or_none(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, (dict, list)) else None


class _Job:
    """State and DB access of one running import."""

    def __init__(self, db: Any, user: Any, job: TrackingImport) -> None:
        self.db = db
        self.user = user
        self.job = job
        self.s = get_settings()
        self.counts: dict[str, int] = {
            "experiments": 0,
            "runs": 0,
            "metrics": 0,
            "params": 0,
            "files": 0,
            "artifact_bytes": 0,
            "models": 0,
            "skipped": 0,
            "failed": 0,
        }
        self.truncated: str | None = None
        self.errors: list[str] = []
        self.stop_files = False
        self.workspace_id = job.workspace_id
        self.id_map: dict[str, str] = {}
        self.exp_of_run: dict[str, Experiment] = {}

    def save(self) -> None:
        self.job.counts = dict(self.counts)
        self.db.commit()

    # -- caps

    def max_runs(self, asked: int) -> int:
        cap = max(1, int(self.s.tracking_import_max_runs * svc.plan_scale(self.db, self.workspace_id)))
        return max(1, min(asked, cap))

    # -- one run

    def create_run(self, exp: Experiment, name: str | None, start_ms: int | None) -> tuple[Any, TrackingRun]:
        try:
            run, tr = svc.create_run(self.db, self.user, exp, name=name, start_ms=start_ms)
        except ApiError as err:
            if err.code == "tracking_workspace_limit":
                self.truncated = "the workspace limit for runs was reached"
                raise _Stop from err
            if err.code == "tracking_key_invalid" and name:
                run, tr = svc.create_run(self.db, self.user, exp, name=None, start_ms=start_ms)
            else:
                raise
        return run, tr

    def log(self, run_id: str, params: list[tuple[str, Any]], tags: list[tuple[str, Any]], metrics: list[dict[str, Any]]) -> None:
        """Log in chunks within the per-request caps; entries the caps refuse are counted as skipped."""
        s = self.s
        good_params: list[tuple[str, Any]] = []
        for k, v in params:
            try:
                svc.clean_value(svc.clean_key(k, "param"), v, "param")
            except ApiError:
                self.counts["skipped"] += 1
                continue
            good_params.append((k, v))
        good_tags: list[tuple[str, Any]] = []
        for k, v in tags:
            try:
                svc.clean_value(svc.clean_key(k, "tag"), v, "tag")
            except ApiError:
                self.counts["skipped"] += 1
                continue
            good_tags.append((k, v))
        over_p = len(good_params) - s.tracking_max_params_per_run
        if over_p > 0:
            self.counts["skipped"] += over_p
            good_params = good_params[: s.tracking_max_params_per_run]
        over_t = len(good_tags) - s.tracking_max_tags_per_run
        if over_t > 0:
            self.counts["skipped"] += over_t
            good_tags = good_tags[: s.tracking_max_tags_per_run]
        good_metrics: list[dict[str, Any]] = []
        keys: set[str] = set()
        for m in metrics:
            try:
                key = svc.clean_metric(m)[0]
            except ApiError:
                self.counts["skipped"] += 1
                continue
            if key not in keys and len(keys) >= s.tracking_max_metric_keys_per_run:
                self.counts["skipped"] += 1
                continue
            keys.add(key)
            good_metrics.append(m)
        over_m = len(good_metrics) - s.tracking_max_metric_points_per_run
        if over_m > 0:
            self.counts["skipped"] += over_m
            good_metrics = good_metrics[: s.tracking_max_metric_points_per_run]

        def chunks(items: list[Any], n: int) -> Iterator[list[Any]]:
            for i in range(0, max(len(items), 1), n):
                yield items[i : i + n]

        pc = list(chunks(good_params, s.tracking_max_batch_params))
        tc = list(chunks(good_tags, s.tracking_max_batch_tags))
        mc = list(chunks(good_metrics, s.tracking_max_batch_metrics))
        for i in range(max(len(pc), len(tc), len(mc))):
            p = pc[i] if i < len(pc) else []
            t = tc[i] if i < len(tc) else []
            m = mc[i] if i < len(mc) else []
            if not (p or t or m):
                continue
            try:
                svc.log_batch(self.db, run_id, params=p, tags=t, metrics=m)
            except ApiError as err:
                self.db.rollback()
                if err.code == "tracking_workspace_limit":
                    self.truncated = "the workspace limit for metric points was reached"
                    raise _Stop from err
                raise
            self.counts["params"] += len(p)
            self.counts["metrics"] += len(m)

    def finish(self, run: Any, status_name: str, end_ms: int | None) -> None:
        svc.finish_run(self.db, run, status_name, end_ms)

    def note_and_parent(self, tr: TrackingRun, notes: str | None) -> None:
        if notes:
            try:
                svc.set_notes(tr, notes)
            except ApiError:
                self.counts["skipped"] += 1
        self.db.commit()

    # -- files

    def store_file(self, tr: TrackingRun, path: str, size: int, digest: str, tmp: Any) -> None:
        """Record a downloaded artifact like an upload would (per-run and workspace caps)."""
        from pycaret_server.billing.plans import check_storage_left
        from pycaret_server.storage import get_object_store

        s = self.s
        try:
            path = svc.clean_path(path)
        except ApiError:
            self.counts["skipped"] += 1
            return
        locked = svc.lock_tracking_run(self.db, tr.run_id)
        if locked.file_count >= s.tracking_max_files_per_run or locked.file_bytes + size > s.tracking_max_file_bytes_per_run:
            self.db.rollback()
            self.counts["skipped"] += 1
            return
        try:
            check_storage_left(self.db, self.workspace_id, adding=size)
            svc.check_workspace_bytes(self.db, self.workspace_id, size)
        except ApiError:
            self.db.rollback()
            self.stop_files = True
            self.truncated = "the workspace storage limit was reached"
            self.counts["skipped"] += 1
            return
        uri = get_object_store().put_file(f"tracking/{self.workspace_id}/{tr.run_id}/{uuid.uuid4().hex}", tmp)
        try:
            self.db.add(
                TrackingFile(
                    run_id=tr.run_id,
                    name=path,
                    uri=uri,
                    size_bytes=size,
                    sha256=digest,
                    content_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
                )
            )
            locked.file_count += 1
            locked.file_bytes += size
            self.db.commit()
        except BaseException:
            self.db.rollback()
            with contextlib.suppress(Exception):
                get_object_store().delete(uri)
            raise
        self.counts["files"] += 1
        self.counts["artifact_bytes"] += size


# ------------------------------------------------------------ MLflow-protocol


def _walk(src: Source, run_id: str, path: str, depth: int, out: list[tuple[str, int | None]], budget: int) -> None:
    for entry in src.artifacts(run_id, path):
        p = entry.get("path")
        if not isinstance(p, str) or len(out) >= budget:
            continue
        if entry.get("is_dir"):
            if depth < MAX_DEPTH:
                _walk(src, run_id, p, depth + 1, out, budget)
        else:
            out.append((p, _int(entry.get("file_size"))))


def _import_artifacts(j: _Job, src: Source, source_run: dict[str, Any], tr: TrackingRun) -> None:
    info = source_run.get("info") or {}
    run_id = str(info.get("run_id") or info.get("run_uuid") or "")
    uri = info.get("artifact_uri") if isinstance(info.get("artifact_uri"), str) else None
    try:
        files: list[tuple[str, int | None]] = []
        _walk(src, run_id, "", 0, files, j.s.tracking_max_files_per_run + 200)
    except ImportSourceError:
        j.counts["skipped"] += 1
        return
    cap = svc.file_cap(j.db, j.workspace_id)
    for path, size in files:
        if j.stop_files:
            j.counts["skipped"] += 1
            continue
        if size is not None and size > cap:
            j.counts["skipped"] += 1
            continue
        try:
            got = src.download(run_id, path, uri, cap)
        except ImportSourceError:
            j.counts["skipped"] += 1
            continue
        if got is None:
            j.counts["skipped"] += 1
            continue
        tmp, real, digest = got
        try:
            j.store_file(tr, path, real, digest, tmp)
        finally:
            tmp.close()


def _import_one_run(j: _Job, src: Source, exp: Experiment, sr: dict[str, Any], opts: dict[str, Any], parents: dict[str, str]) -> None:
    info = sr.get("info") or {}
    data = sr.get("data") or {}
    src_id = str(info.get("run_id") or info.get("run_uuid") or "")
    if not src_id:
        j.counts["failed"] += 1
        return
    tags = _kv(data.get("tags"))
    params = _kv(data.get("params"))
    name = info.get("run_name") if isinstance(info.get("run_name"), str) and info.get("run_name") else tags.get("mlflow.runName")
    notes = tags.get("mlflow.note.content") if isinstance(tags.get("mlflow.note.content"), str) else None
    start = _int(info.get("start_time"))
    end = _int(info.get("end_time"))
    source_status = str(info.get("status") or "FINISHED").upper()
    run, tr = j.create_run(exp, name if isinstance(name, str) else None, start)
    run_id = run.id
    j.id_map[src_id] = run_id
    j.exp_of_run[src_id] = exp
    parent = tags.get("mlflow.parentRunId")
    if isinstance(parent, str) and parent:
        parents[src_id] = parent

    keep_tags = [(k, v) for k, v in tags.items() if k not in _SPECIAL_TAGS and isinstance(k, str)]
    keep_tags += [("import.source_run_id", src_id), ("import.source", j.job.source or "")]
    mapped = _MLFLOW_STATUS.get(source_status)
    if mapped is None:
        mapped = "failed"
        keep_tags.append(("import.note", "the source run had not finished when it was imported"))
        notes = ((notes + "\n\n") if notes else "") + "Imported while the source run had not finished."

    metrics: list[dict[str, Any]] = []
    latest = data.get("metrics") or []
    room = j.s.tracking_max_metric_points_per_run
    for item in latest:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            continue
        key = item["key"]
        pts: list[dict[str, Any]] = []
        try:
            pts = src.history(src_id, key, max(1, room - len(metrics)))
        except ImportSourceError:
            pts = []
        if not pts:
            pts = [item]
        for p in pts:
            metrics.append(
                {"key": key, "value": p.get("value"), "step": _int(p.get("step")) or 0, "timestamp": _int(p.get("timestamp"))}
            )
        if len(metrics) >= room:
            break
    j.log(run_id, list(params.items()), keep_tags, metrics)
    j.note_and_parent(tr, notes)

    inputs = ((sr.get("inputs") or {}).get("dataset_inputs")) or []
    items: list[dict[str, Any]] = []
    for di in inputs:
        ds = (di or {}).get("dataset") or {}
        if not isinstance(ds.get("name"), str):
            continue
        ctx = _kv((di or {}).get("tags")).get("mlflow.data.context")
        items.append(
            {
                "name": ds.get("name"),
                "digest": ds.get("digest") if isinstance(ds.get("digest"), str) else "",
                "source_type": ds.get("source_type"),
                "source": ds.get("source") if isinstance(ds.get("source"), str) else None,
                "schema": _json_or_none(ds.get("schema")),
                "profile": _json_or_none(ds.get("profile")),
                "context": ctx if isinstance(ctx, str) else "",
            }
        )
    if items:
        try:
            svc.log_inputs(j.db, tr, items)
        except ApiError:
            j.db.rollback()
            j.counts["skipped"] += len(items)

    if opts.get("include_artifacts") and not j.stop_files:
        _import_artifacts(j, src, sr, tr)
    j.finish(run, mapped, end)
    j.counts["runs"] += 1


def _model_folder(source: str | None) -> str:
    """Folder of the model inside its run from a source address (``runs:/<id>/model``, an artifacts URL)."""
    if not source:
        return "model"
    if source.startswith("runs:/"):
        return source[len("runs:/") :].partition("/")[2].strip("/") or "model"
    if "/artifacts/" in source:
        return source.split("/artifacts/", 1)[1].strip("/") or "model"
    return "model"


def _make_servable(j: _Job, run_id: str, source: str | None, version: Any, name: str) -> None:
    """When the imported run files hold an MLflow-format model, package it and link it to the version.

    Best effort: a model the reader cannot serve (custom code, no MLmodel, files not imported) stays
    a record for lineage, exactly as before.
    """
    from pycaret_server.tracking import mlflow_models

    try:
        files = [(f.name, f.uri, int(f.size_bytes)) for f in svc.files_of(j.db, run_id)]
        if not files:
            return
        p = mlflow_models.package_from_files(
            j.db, j.user, j.workspace_id, files, _model_folder(source),
            name=name, register=False,
        )
    except ApiError:
        j.db.rollback()
        return
    except Exception:  # noqa: BLE001 - never fail an import because a model could not be packaged
        j.db.rollback()
        return
    p.registered_model_version_id = version.id
    j.db.commit()
    j.counts["servable"] = j.counts.get("servable", 0) + 1  # shown in the job counts


def _import_models(j: _Job, src: Source, fallback_exp: Callable[[], Experiment], names_filter: bool) -> None:
    for n, rm in enumerate(src.registered_models()):
        if n >= MAX_MODELS:
            j.counts["skipped"] += 1
            break
        name = rm.get("name")
        if not isinstance(name, str) or not name:
            continue
        for v, ver in enumerate(src.model_versions(name)):
            if v >= MAX_VERSIONS_PER_MODEL:
                j.counts["skipped"] += 1
                break
            src_run = ver.get("run_id") if isinstance(ver.get("run_id"), str) else None
            if names_filter and (not src_run or src_run not in j.id_map):
                continue
            try:
                exp = j.exp_of_run.get(src_run or "") or fallback_exp()
                run_id = j.id_map.get(src_run or "")
                tr = j.db.get(TrackingRun, run_id) if run_id else None
                version = str(ver.get("version", ""))
                m = svc.create_logged_model(
                    j.db,
                    j.user,
                    exp,
                    run=tr,
                    name=f"{name} v{version}"[:128],
                    flavor="imported",
                    tags={"import.source_model": name, "import.source_version": version},
                )
                svc.finalize_model(j.db, m, "ready")
                vtags = {k: v2 for k, v2 in _kv(ver.get("tags")).items()}
                stage = ver.get("current_stage")
                if isinstance(stage, str) and stage:
                    vtags["import.source_stage"] = stage
                vtags["import.source_version"] = version
                source = ver.get("source") if isinstance(ver.get("source"), str) else None
                rv = svc.register_logged_model(
                    j.db,
                    j.user,
                    m,
                    name,
                    description=ver.get("description") if isinstance(ver.get("description"), str) else None,
                    tags=vtags,
                    source=(f"imported from {j.job.source}: {source}" if source else None),
                    run_id=run_id,
                )
                j.counts["models"] += 1
                if run_id:
                    _make_servable(j, run_id, source, rv, name)
            except ApiError as err:
                j.db.rollback()
                if err.code == "tracking_workspace_limit" and "experiments" in str(err.detail):
                    j.truncated = "the workspace limit was reached"
                    return
                j.counts["skipped"] += 1


def _run_mlflow(j: _Job, secret: dict[str, Any]) -> None:
    opts = j.job.options or {}
    s = j.s
    src = Source(
        secret["base"],
        token=secret.get("token"),
        username=secret.get("username"),
        password=secret.get("password"),
        timeout=s.tracking_import_timeout_seconds,
    )
    try:
        wanted = opts.get("experiment_names") or None
        limit = j.max_runs(int(opts.get("max_runs") or 1000))
        exps = []
        for e in src.experiments():
            if not isinstance(e.get("name"), str) or not (e.get("experiment_id") or e.get("id")):
                continue
            if wanted and e["name"] not in wanted:
                continue
            exps.append(e)
            if len(exps) >= MAX_EXPERIMENTS:
                break
        parents: dict[str, str] = {}
        done = 0
        order = list(exps)
        fallback: list[Experiment] = []
        try:
            for pos, e in enumerate(order):
                exp_id = str(e.get("experiment_id") or e.get("id"))
                try:
                    exp, _created = svc.get_or_create_experiment(j.db, j.user, j.job.project_id, e["name"])
                except ApiError as err:
                    j.db.rollback()
                    if err.code == "tracking_workspace_limit":
                        j.truncated = "the workspace limit for experiments was reached"
                        raise _Stop from err
                    j.counts["skipped"] += 1
                    continue
                j.counts["experiments"] += 1
                for sr in src.runs(exp_id):
                    if done >= limit:
                        j.truncated = f"stopped at the limit of {limit} runs"
                        raise _Stop
                    try:
                        _import_one_run(j, src, exp, sr, opts, parents)
                        done += 1
                    except _Stop:
                        raise
                    except ImportSourceError:
                        raise
                    except Exception as err:  # noqa: BLE001 - one bad run never stops the job
                        j.db.rollback()
                        log.warning("import: a run was not imported (%s)", type(err).__name__)
                        j.counts["failed"] += 1
                        done += 1
                    j.save()
                if done >= limit and pos + 1 < len(order):
                    for nxt in order[pos + 1 :]:
                        if next(iter(src.runs(str(nxt.get("experiment_id") or nxt.get("id")), 1)), None) is not None:
                            j.truncated = f"stopped at the limit of {limit} runs"
                            raise _Stop
        except _Stop:
            pass
        for child, parent in parents.items():
            new_child, new_parent = j.id_map.get(child), j.id_map.get(parent)
            if not new_child or not new_parent:
                continue
            tr = j.db.get(TrackingRun, new_child)
            try:
                svc.set_parent(j.db, j.user, tr, new_parent)
                j.db.commit()
            except ApiError:
                j.db.rollback()
                j.counts["skipped"] += 1
        if opts.get("include_models"):
            def fb() -> Experiment:
                if not fallback:
                    exp, _c = svc.get_or_create_experiment(j.db, j.user, j.job.project_id, "Imported models")
                    fallback.append(exp)
                return fallback[0]

            try:
                _import_models(j, src, fb, bool(wanted))
            except ImportSourceError as err:
                if err.status_code not in (404, 405, 501):
                    raise
    finally:
        src.close()


# ------------------------------------------------------------------- W&B


def _run_wandb(j: _Job, payload: dict[str, Any]) -> None:
    runs: list[import_wandb.WandbRun] = payload["runs"]
    history: dict[str, list[dict[str, Any]]] = payload["history"]
    limit = j.max_runs(int(j.job.options.get("max_runs") or j.s.tracking_import_max_runs))
    by_name = {r.name: r for r in runs}
    for name in history:
        if name not in by_name:
            by_name[name] = import_wandb.WandbRun(name=name)
    exp, _c = svc.get_or_create_experiment(j.db, j.user, j.job.project_id, "W&B import")
    j.counts["experiments"] = 1
    try:
        for n, r in enumerate(by_name.values()):
            if n >= limit:
                j.truncated = f"stopped at the limit of {limit} runs"
                break
            try:
                start = r.created_ms
                run, tr = j.create_run(exp, r.name, start)
                end = start + int(r.runtime_s * 1000) if start and r.runtime_s else None
                ts0 = start or svc.now_ms()
                metrics = [{"key": k, "value": v, "step": 0, "timestamp": ts0} for k, v in r.summary.items()]
                for p in history.get(r.name, []):
                    metrics.append({**p, "timestamp": p.get("timestamp") or ts0})
                tags = list(r.tags.items()) + [("import.source", "wandb")]
                notes = r.notes
                if r.still_running:
                    notes = ((notes + "\n\n") if notes else "") + "Imported while the source run had not finished."
                j.log(run.id, list(r.params.items()), tags, metrics)
                j.note_and_parent(tr, notes)
                j.finish(run, r.state, end)
                j.counts["runs"] += 1
            except _Stop:
                break
            except Exception as err:  # noqa: BLE001
                j.db.rollback()
                log.warning("import: a W&B run was not imported (%s)", type(err).__name__)
                j.counts["failed"] += 1
            j.save()
    finally:
        j.save()


# ------------------------------------------------------------------ runner


def run_job(job_id: str, secret: dict[str, Any]) -> None:
    """Work one import job to its end and record the outcome (never raises)."""
    with session_mod.session_factory() as db:
        job = db.get(TrackingImport, job_id)
        if job is None:
            return
        user = db.get(User, job.created_by)
        j = _Job(db, user, job)
        try:
            from pycaret_server.auth.workspace_binding import bind_session

            if secret.get("bound"):
                bind_session(db, secret["bound"])
            job.status, job.started_at = "running", datetime.now(UTC)
            db.commit()
            if job.kind == "mlflow":
                _run_mlflow(j, secret)
            else:
                _run_wandb(j, secret)
            outcome = "succeeded"
            if j.truncated or j.counts["failed"]:
                outcome = "partial"
            job.status = outcome
            if j.truncated:
                job.error = j.truncated[:1000].capitalize() + "."
        except ImportSourceError as err:
            db.rollback()
            job.status = "partial" if j.counts["runs"] else "failed"
            job.error = str(err)[:1000]
        except Exception as err:  # noqa: BLE001
            db.rollback()
            log.exception("import job %s failed", job_id)
            job.status = "partial" if j.counts["runs"] else "failed"
            job.error = f"the import stopped on an unexpected error ({type(err).__name__})"
        job.counts = dict(j.counts)
        job.finished_at = datetime.now(UTC)
        job.options = dict(job.options or {})
        db.commit()


def start(job_id: str, secret: dict[str, Any]) -> None:
    """Run the job in a background thread (inline in tests)."""
    if RUN_INLINE:
        run_job(job_id, secret)
        return
    threading.Thread(target=run_job, args=(job_id, secret), name="tracking-import", daemon=True).start()


def mark_stale(db: Any, workspace_id: str, hours: int = 2) -> None:
    """Jobs left queued or running by a restart are closed as failed."""
    from datetime import timedelta

    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    rows = db.scalars(
        select(TrackingImport).where(
            TrackingImport.workspace_id == workspace_id,
            TrackingImport.status.in_(("queued", "running")),
            TrackingImport.created_at < cutoff,
        )
    ).all()
    for r in rows:
        r.status, r.error, r.finished_at = "failed", "The import was interrupted.", datetime.now(UTC)
    if rows:
        db.commit()

