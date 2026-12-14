"""REST client for experiment tracking (``client.tracking``)."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import tempfile
import time
import urllib.parse
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from mlflow_es._http import HTTPTransport
from mlflow_es.errors import BadRequestError, ConfigurationError, MlflowEsError, NotFoundError
from mlflow_es.tracking import _models

#: Logged-model flavor -> model package flavor (``mlflow_es.packages``).
_PACKAGE_FLAVORS = {
    "sklearn": "sklearn", "xgboost": "xgboost", "lightgbm": "lightgbm", "catboost": "catboost",
    "torch": "pytorch", "keras": "tensorflow", "transformers": "transformers", "onnx": "onnx",
}

#: Per-request caps the server enforces on one ``log-batch``.
MAX_BATCH_METRICS = 1000
MAX_BATCH_PARAMS = 100
MAX_BATCH_TAGS = 100
#: Server limit on one param value (characters); longer values are cut.
MAX_PARAM_VALUE = 6000
MAX_TAG_VALUE = 5000

_UPLOAD_HEADERS = {"Content-Type": "application/octet-stream"}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _quote_path(path: str) -> str:
    """Percent-encode every segment of a relative artifact path."""
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError(f"artifact path may not contain '..': {path!r}")
    return "/".join(urllib.parse.quote(p, safe="") for p in parts)


def _join(*parts: str | None) -> str:
    return "/".join(p.strip("/") for p in parts if p and p.strip("/"))


def stringify(value: Any, limit: int) -> str:
    """``str(value)`` cut to ``limit`` characters (params and tags are text)."""
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def metric_point(
    key: str, value: Any, step: int = 0, timestamp: int | None = None
) -> dict[str, Any] | None:
    """One wire-format metric point, or ``None`` for a value the server refuses (NaN, inf)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if isinstance(value, bool) or not math.isfinite(number):
        return None
    return {
        "key": str(key),
        "value": number,
        "step": int(step),
        "timestamp": int(timestamp) if timestamp is not None else _now_ms(),
    }


def _chunks(items: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _entries(payload: Any) -> list[dict[str, Any]]:
    """Normalise a one-level artifact listing to ``[{name, path, is_dir, size}]``."""
    if isinstance(payload, Mapping):
        raw: list[Any] = []
        for k in ("entries", "items", "files", "dirs", "directories"):
            part = payload.get(k)
            if isinstance(part, list):
                is_dir_group = k in ("dirs", "directories")
                for e in part:
                    if is_dir_group and isinstance(e, Mapping):
                        e = {**e, "is_dir": True}
                    elif is_dir_group:
                        e = {"path": str(e), "is_dir": True}
                    raw.append(e)
    else:
        raw = list(payload or [])
    out: list[dict[str, Any]] = []
    for e in raw:
        if isinstance(e, str):
            e = {"path": e}
        path = str(e.get("path") or e.get("name") or "")
        is_dir = bool(e.get("is_dir") or e.get("type") in ("dir", "directory", "folder"))
        out.append(
            {
                "name": str(e.get("name") or path.rsplit("/", 1)[-1]),
                "path": path,
                "is_dir": is_dir,
                "size": e.get("size_bytes", e.get("size")),
            }
        )
    return out


class TrackingClient:
    """Experiment tracking over the native REST API (``/tracking/...``).

    Reach it as ``client.tracking``. Everything here takes explicit ids; the
    fluent module :mod:`mlflow_es.tracking` keeps an active run for you.
    """

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    # ------------------------------------------------------------ experiments

    def get_or_create_experiment(self, project_id: str, name: str) -> dict[str, Any]:
        """Return the experiment ``name`` of a project, creating it when missing."""
        return self._http.json(
            "POST", "/tracking/experiments", json={"project_id": project_id, "name": name}
        )

    def list_experiments(
        self,
        *,
        workspace_id: str | None = None,
        project_id: str | None = None,
        view: str = "active",
    ) -> list[dict[str, Any]]:
        """Experiments of a workspace or project; ``view`` is active, deleted or all."""
        if not (workspace_id or project_id):
            raise ValueError("pass workspace_id or project_id")
        return self._http.json(
            "GET",
            "/tracking/experiments",
            params={"workspace_id": workspace_id, "project_id": project_id, "view": view},
        )

    def update_experiment(
        self,
        experiment_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        tags: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if description is not None:
            body["description"] = description
        if tags is not None:
            body["tags"] = {str(k): stringify(v, MAX_TAG_VALUE) for k, v in tags.items()}
        return self._http.json("PATCH", f"/tracking/experiments/{experiment_id}", json=body)

    def delete_experiment(self, experiment_id: str) -> None:
        """Soft delete; :meth:`restore_experiment` brings it back."""
        self._http.json("DELETE", f"/tracking/experiments/{experiment_id}")

    def restore_experiment(self, experiment_id: str) -> dict[str, Any] | None:
        return self._http.json("POST", f"/tracking/experiments/{experiment_id}/restore")

    # ------------------------------------------------------------------ runs

    def create_run(
        self,
        experiment_id: str,
        *,
        name: str | None = None,
        start_time: int | None = None,
        params: Mapping[str, Any] | None = None,
        tags: Mapping[str, Any] | None = None,
        parent_run_id: str | None = None,
        notes: str | None = None,
        repro: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Start a run (status ``running``).

        ``repro`` is the run's provenance (see :func:`mlflow_es.reproducibility.capture_provenance`),
        recorded once with the run; a refused value never fails the run.
        """
        body: dict[str, Any] = {"experiment_id": experiment_id}
        if name is not None:
            body["name"] = name
        if start_time is not None:
            body["start_time"] = int(start_time)
        if params:
            body["params"] = {str(k): stringify(v, MAX_PARAM_VALUE) for k, v in params.items()}
        if tags:
            body["tags"] = {str(k): stringify(v, MAX_TAG_VALUE) for k, v in tags.items()}
        if parent_run_id:
            body["parent_run_id"] = parent_run_id
        if notes is not None:
            body["notes"] = notes
        if repro:
            body["repro"] = dict(repro)
        return self._http.json("POST", "/tracking/runs", json=body)

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/tracking/runs/{run_id}")

    def update_run(
        self, run_id: str, *, name: str | None = None, notes: str | None = None
    ) -> dict[str, Any]:
        body = {k: v for k, v in (("name", name), ("notes", notes)) if v is not None}
        return self._http.json("PATCH", f"/tracking/runs/{run_id}", json=body)

    def set_notes(self, run_id: str, notes: str) -> dict[str, Any]:
        """Set the free-text (markdown) notes of a run."""
        return self.update_run(run_id, notes=notes)

    def finish_run(
        self, run_id: str, status: str = "succeeded", end_time: int | None = None
    ) -> dict[str, Any]:
        """Set the final status: ``succeeded``, ``failed`` or ``cancelled``."""
        body: dict[str, Any] = {"status": status}
        if end_time is not None:
            body["end_time"] = int(end_time)
        return self._http.json("POST", f"/tracking/runs/{run_id}/finish", json=body)

    def delete_run(self, run_id: str) -> None:
        """Soft delete; :meth:`restore_run` brings it back."""
        self._http.json("DELETE", f"/tracking/runs/{run_id}")

    def restore_run(self, run_id: str) -> dict[str, Any] | None:
        return self._http.json("POST", f"/tracking/runs/{run_id}/restore")

    def delete_tag(self, run_id: str, key: str) -> None:
        self._http.json(
            "DELETE", f"/tracking/runs/{run_id}/tags/{urllib.parse.quote(key, safe='')}"
        )

    # --------------------------------------------------------------- logging

    def log_params(self, run_id: str, params: Mapping[str, Any]) -> None:
        """Log params (text; a param cannot change once logged), 100 per request."""
        items = [(str(k), stringify(v, MAX_PARAM_VALUE)) for k, v in params.items()]
        for chunk in _chunks(items, MAX_BATCH_PARAMS):
            self._http.json("POST", f"/tracking/runs/{run_id}/params", json={"params": dict(chunk)})

    def set_tags(self, run_id: str, tags: Mapping[str, Any]) -> None:
        """Set tags (overwritable), 100 per request."""
        items = [(str(k), stringify(v, MAX_TAG_VALUE)) for k, v in tags.items()]
        for chunk in _chunks(items, MAX_BATCH_TAGS):
            self._http.json("POST", f"/tracking/runs/{run_id}/tags", json={"tags": dict(chunk)})

    def log_metrics(
        self,
        run_id: str,
        metrics: Mapping[str, Any],
        *,
        step: int = 0,
        timestamp: int | None = None,
    ) -> None:
        """Log one point per metric at ``step``; non-finite values are skipped."""
        ts = timestamp if timestamp is not None else _now_ms()
        points = [p for k, v in metrics.items() if (p := metric_point(k, v, step, ts))]
        self.log_batch(run_id, metrics=points)

    def log_batch(
        self,
        run_id: str,
        *,
        params: Mapping[str, Any] | None = None,
        tags: Mapping[str, Any] | None = None,
        metrics: Iterable[Mapping[str, Any]] = (),
    ) -> None:
        """Log params, tags and metric points, split into requests within the server caps
        (1000 metric points, 100 params, 100 tags each)."""
        p_items = [(str(k), stringify(v, MAX_PARAM_VALUE)) for k, v in (params or {}).items()]
        t_items = [(str(k), stringify(v, MAX_TAG_VALUE)) for k, v in (tags or {}).items()]
        m_items = [dict(m) for m in metrics]
        pi = ti = mi = 0
        while pi < len(p_items) or ti < len(t_items) or mi < len(m_items):
            body = {
                "params": dict(p_items[pi : pi + MAX_BATCH_PARAMS]),
                "tags": dict(t_items[ti : ti + MAX_BATCH_TAGS]),
                "metrics": m_items[mi : mi + MAX_BATCH_METRICS],
            }
            pi += MAX_BATCH_PARAMS
            ti += MAX_BATCH_TAGS
            mi += MAX_BATCH_METRICS
            self._http.json("POST", f"/tracking/runs/{run_id}/log-batch", json=body)

    def metric_history(
        self, run_id: str, key: str | None = None, *, max_points: int = 1000
    ) -> list[dict[str, Any]] | dict[str, list[dict[str, Any]]]:
        """Points ``{step, value, timestamp}`` of ``key`` (a list), or of every metric (a dict)."""
        data = self._http.json(
            "GET", f"/tracking/runs/{run_id}/metrics", params={"key": key, "max_points": max_points}
        )
        metrics = (data or {}).get("metrics", {})
        return metrics.get(key, []) if key is not None else metrics

    def search_runs(
        self,
        experiment_ids: Sequence[str] | None = None,
        *,
        project_id: str | None = None,
        filter: str | None = None,  # noqa: A002 - mirrors the REST field
        order_by: Sequence[str] | None = None,
        max_results: int | None = 1000,
        page_size: int = 1000,
        view: str = "active",
        include: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield runs matching ``filter`` (``metrics.acc > 0.9 AND params.model = 'rf'``),
        following ``next_page_token`` until ``max_results`` (``None`` = all) are produced."""
        if not experiment_ids and not project_id:
            raise ValueError("pass experiment_ids or project_id")
        produced = 0
        token: str | None = None
        while True:
            want = page_size if max_results is None else min(page_size, max_results - produced)
            if want <= 0:
                return
            body: dict[str, Any] = {"max_results": max(1, min(1000, want)), "view": view}
            if experiment_ids:
                body["experiment_ids"] = list(experiment_ids)
            else:
                body["project_id"] = project_id
            if filter:
                body["filter"] = filter
            if order_by:
                body["order_by"] = list(order_by)
            if include:
                body["include"] = list(include)
            if token:
                body["page_token"] = token
            page = self._http.json("POST", "/tracking/runs/search", json=body) or {}
            for run in page.get("runs", []):
                yield run
                produced += 1
                if max_results is not None and produced >= max_results:
                    return
            token = page.get("next_page_token")
            if not token:
                return

    # ---------------------------------------------------------------- inputs

    def log_inputs(self, run_id: str, datasets: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
        """Link datasets to a run: ``[{"dataset_id": ...}]`` or described ones
        (``name``, ``digest``, ``schema``, ``profile``, ``context``)."""
        return self._http.json(
            "POST", f"/tracking/runs/{run_id}/inputs", json={"datasets": [dict(d) for d in datasets]}
        )

    def log_input(
        self,
        run_id: str,
        data: Any = None,
        *,
        dataset_id: str | None = None,
        name: str | None = None,
        context: str | None = None,
        source: str | None = None,
    ) -> dict[str, Any] | None:
        """Link one dataset: a platform ``dataset_id`` or a pandas / numpy object, which
        is described (name, sha256 digest of a content sample, schema, rows/cols) not uploaded."""
        entry: dict[str, Any] = {}
        if dataset_id:
            entry["dataset_id"] = dataset_id
        if data is not None:
            entry.update(describe_dataset(data))
        if name:
            entry["name"] = name
        entry.setdefault("name", "dataset")
        if context:
            entry["context"] = context
        if source:
            entry["source"] = source
        return self.log_inputs(run_id, [entry])

    # ------------------------------------------------------------- artifacts

    def _put(self, url_path: str, data: bytes) -> dict[str, Any] | None:
        return self._http.json(
            "PUT", url_path, content=data, headers=_UPLOAD_HEADERS, timeout=300.0
        )

    def log_artifact(
        self, run_id: str, local_path: str | os.PathLike[str], artifact_path: str | None = None
    ) -> dict[str, Any] | None:
        """Upload one file as ``<artifact_path>/<file name>`` of the run."""
        src = Path(local_path)
        if not src.is_file():
            raise FileNotFoundError(f"not a file: {src}")
        return self.log_artifact_bytes(run_id, src.read_bytes(), _join(artifact_path, src.name))

    def log_artifact_bytes(self, run_id: str, data: bytes, artifact_file: str) -> dict[str, Any] | None:
        """Upload ``data`` as the file ``artifact_file`` (relative path) of the run."""
        quoted = _quote_path(artifact_file)
        if not quoted:
            raise ValueError("artifact_file is empty")
        return self._put(f"/tracking/runs/{run_id}/files/{quoted}", data)

    def log_artifacts(
        self, run_id: str, local_dir: str | os.PathLike[str], artifact_path: str | None = None
    ) -> list[str]:
        """Upload every file under ``local_dir`` keeping the relative layout; returns the paths."""
        root = Path(local_dir)
        if not root.is_dir():
            raise NotADirectoryError(f"not a directory: {root}")
        sent: list[str] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for fname in sorted(filenames):
                full = Path(dirpath) / fname
                rel = full.relative_to(root).as_posix()
                dest = _join(artifact_path, rel)
                self.log_artifact_bytes(run_id, full.read_bytes(), dest)
                sent.append(dest)
        return sent

    def list_artifacts(self, run_id: str, path: str | None = None) -> list[dict[str, Any]]:
        """One level of the run's files: ``[{name, path, is_dir, size}]``."""
        data = self._http.json(
            "GET", f"/tracking/runs/{run_id}/artifacts", params={"path": path or None}
        )
        return _entries(data)

    def files_url(self, run_id: str, path: str) -> dict[str, Any]:
        """``{url, expires_in, direct}``: a presigned object-store URL when ``direct``."""
        return self._http.json("GET", f"/tracking/runs/{run_id}/files-url/{_quote_path(path)}")

    def _download_file(self, run_id: str, path: str, dest: Path) -> Path:
        info: dict[str, Any] = {}
        try:
            info = self.files_url(run_id, path) or {}
        except MlflowEsError:
            info = {}
        if info.get("direct") and info.get("url"):
            # Presigned URL on another origin: fetch it without our credentials.
            return self._http.download_to(info["url"], dest, bare=True)
        return self._http.download_to(f"/tracking/runs/{run_id}/files/{_quote_path(path)}", dest)

    def download_artifacts(
        self, run_id: str, path: str = "", dst: str | os.PathLike[str] | None = None
    ) -> Path:
        """Download a file or a whole folder of the run into ``dst`` (a temp dir by default).

        Returns the local path of the file or folder.
        """
        base = Path(dst) if dst is not None else Path(tempfile.mkdtemp(prefix="mlflow-es-"))
        path = path.strip("/")
        children: list[dict[str, Any]] | None = None
        if path:
            try:
                children = self.list_artifacts(run_id, path) or None
            except (NotFoundError, BadRequestError):
                children = None  # not a folder: treat it as a file
        if path and not children:
            return self._download_file(run_id, path, base / path.rsplit("/", 1)[-1])
        root = base / path.rsplit("/", 1)[-1] if path else base
        root.mkdir(parents=True, exist_ok=True)
        stack = [path]
        while stack:
            current = stack.pop()
            for e in self.list_artifacts(run_id, current or None):
                rel = e["path"] or _join(current, e["name"])
                if e["is_dir"]:
                    stack.append(rel)
                else:
                    sub = rel[len(path) :].lstrip("/") if path else rel
                    self._download_file(run_id, rel, root / sub)
        return root

    def log_text(self, run_id: str, text: str, artifact_file: str) -> None:
        self.log_artifact_bytes(run_id, text.encode("utf-8"), artifact_file)

    def log_dict(self, run_id: str, data: Mapping[str, Any], artifact_file: str) -> None:
        """Store ``data`` as pretty JSON."""
        payload = json.dumps(_models.json_safe(data), indent=2, sort_keys=True)
        self.log_artifact_bytes(run_id, payload.encode("utf-8"), artifact_file)

    def log_figure(
        self, run_id: str, figure: Any, artifact_file: str = "figure.png", *, dpi: int = 150
    ) -> None:
        """Save a matplotlib figure as PNG (matplotlib is imported only by the caller)."""
        buf = io.BytesIO()
        figure.savefig(buf, format="png", dpi=dpi, bbox_inches="tight")
        self.log_artifact_bytes(run_id, buf.getvalue(), artifact_file)

    def log_image(self, run_id: str, image: Any, artifact_file: str = "image.png") -> None:
        """Save a PIL image or a numpy array (HxW, HxWx3/4; floats in 0..1 are scaled) as PNG."""
        try:
            from PIL import Image
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise ConfigurationError(
                "log_image needs Pillow: pip install pillow (or log a PNG with log_artifact)"
            ) from exc
        if not isinstance(image, Image.Image):
            import numpy as np

            arr = np.asarray(image)
            if arr.dtype.kind == "f":
                arr = (np.clip(arr, 0.0, 1.0) * 255).astype("uint8")
            elif arr.dtype != np.uint8:
                arr = np.clip(arr, 0, 255).astype("uint8")
            image = Image.fromarray(arr)
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        self.log_artifact_bytes(run_id, buf.getvalue(), artifact_file)

    def log_confusion_matrix(
        self,
        run_id: str,
        labels: Sequence[Any],
        matrix: Any,
        name: str = "confusion_matrix",
    ) -> None:
        """Store ``confusion_matrices/<name>.json`` ``{"labels", "matrix"}`` (rows = actual)."""
        rows = [[_models.plain_number(v) for v in row] for row in _models.to_list(matrix)]
        if len(rows) != len(labels) or any(len(r) != len(labels) for r in rows):
            raise ValueError("matrix must be square with one row and column per label")
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name) or "confusion_matrix"
        body = {"labels": [str(x) for x in labels], "matrix": rows}
        self.log_artifact_bytes(
            run_id, json.dumps(body).encode("utf-8"), f"confusion_matrices/{safe}.json"
        )

    # ---------------------------------------------------------------- models

    def log_model(
        self,
        model: Any,
        name: str,
        *,
        run_id: str | None = None,
        experiment_id: str | None = None,
        flavor: str | None = None,
        signature: Mapping[str, Any] | None = None,
        input_example: Any = None,
        sample_input: Any = None,
        sample_output: Any = None,
        params: Mapping[str, Any] | None = None,
        tags: Mapping[str, Any] | None = None,
        package: bool | Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Serialise ``model`` with its library's own format and store it as a logged model.

        ``flavor`` is detected (sklearn, xgboost, lightgbm, catboost, torch, keras,
        transformers, onnx, else custom). The ``signature`` is inferred from
        ``sample_input`` / ``input_example`` (pandas DataFrame or numpy array) when not given.
        Models without a native format are saved with joblib or pickle: the server stores
        those files but never loads them.

        ``package`` additionally writes the model in the ``mymlflow-package/1`` format under
        ``package/`` so it can be imported, served on an agent and registered. ``True`` uses
        the defaults; a mapping passes the flavor options of :func:`mlflow_es.packages.save_package`.
        A plain PyTorch ``nn.Module`` (for example after a raw training loop) needs
        ``{"module": "pkg.mod:Class", "init_kwargs": {...}}`` to be rebuilt from its
        ``state_dict``, or ``{"torchscript": True}``.
        """
        flavor = flavor or _models.detect_flavor(model)
        example_source = input_example if input_example is not None else sample_input
        if signature is None and example_source is not None:
            signature = _models.infer_signature(example_source, sample_output)
        example = _models.make_input_example(input_example) if input_example is not None else None
        with tempfile.TemporaryDirectory(prefix="mlflow-es-model-") as tmp:
            files = _models.serialize(model, flavor, Path(tmp))
            if package:
                files += self._package_files(model, flavor, Path(tmp), package, input_example)
            body: dict[str, Any] = {
                "name": name,
                "flavor": flavor,
                "model_type": f"{type(model).__module__}.{type(model).__qualname__}"[-64:],
            }
            if run_id:
                body["run_id"] = run_id
            if experiment_id:
                body["experiment_id"] = experiment_id
            if signature:
                body["signature"] = dict(signature)
            if example is not None:
                body["input_example"] = example
            if params:
                body["params"] = {str(k): stringify(v, 500) for k, v in params.items()}
            if tags:
                body["tags"] = {str(k): stringify(v, MAX_TAG_VALUE) for k, v in tags.items()}
            created = self._http.json("POST", "/tracking/models", json=body)
            model_id = created["id"]
            try:
                for rel, local in files:
                    self._put(
                        f"/tracking/models/{model_id}/files/{_quote_path(rel)}", local.read_bytes()
                    )
            except BaseException:
                try:
                    self._http.json(
                        "POST", f"/tracking/models/{model_id}/finalize", json={"status": "failed"}
                    )
                except MlflowEsError:
                    pass
                raise
            done = self._http.json(
                "POST", f"/tracking/models/{model_id}/finalize", json={"status": "ready"}
            )
        return done or created

    @staticmethod
    def _package_files(
        model: Any, flavor: str, workdir: Path, package: bool | Mapping[str, Any], input_example: Any
    ) -> list[tuple[str, Path]]:
        from mlflow_es import packages

        target = _PACKAGE_FLAVORS.get(flavor)
        if target is None:
            raise ConfigurationError(f"package=... is not available for the {flavor!r} flavor")
        opts = {} if package is True else dict(package)
        opts.setdefault("input_example", input_example)
        dest = workdir / "package"
        try:
            packages.save_package(dest, flavor=target, model=model, **opts)
        except packages.PackageError as exc:
            raise ConfigurationError(f"cannot write the model package: {exc}") from exc
        return _models._walk(dest, "package")  # noqa: SLF001

    def get_model(self, model_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/tracking/models/{model_id}")

    def list_models(self, experiment_id: str) -> list[dict[str, Any]]:
        return self._http.json("GET", f"/tracking/experiments/{experiment_id}/models")

    def delete_model(self, model_id: str) -> None:
        self._http.json("DELETE", f"/tracking/models/{model_id}")

    def register_model(
        self,
        model_id: str,
        name: str,
        *,
        description: str | None = None,
        tags: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a registry version from a logged model (not deployable unless ONNX)."""
        body: dict[str, Any] = {"registered_model_name": name}
        if description is not None:
            body["description"] = description
        if tags:
            body["tags"] = {str(k): str(v) for k, v in tags.items()}
        return self._http.json("POST", f"/tracking/models/{model_id}/register", json=body)

    # ---------------------------------------------- dashboards, alerts, tables, serving

    def list_dashboards(self, workspace_id: str, *, project_id: str | None = None) -> list[dict[str, Any]]:
        """Saved dashboards of a workspace (or one project), without their panels."""
        params = {"project_id": project_id} if project_id else None
        return self._http.json("GET", f"/workspaces/{workspace_id}/tracking/dashboards", params=params)

    def get_dashboard(self, dashboard_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"/tracking/dashboards/{dashboard_id}")

    def create_dashboard(
        self,
        workspace_id: str,
        project_id: str,
        name: str,
        panels: Sequence[Mapping[str, Any]] = (),
        *,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Create a dashboard of panels in a project (panel shapes: see the dashboards guide)."""
        body: dict[str, Any] = {"project_id": project_id, "name": name, "panels": [dict(p) for p in panels]}
        if description is not None:
            body["description"] = description
        return self._http.json("POST", f"/workspaces/{workspace_id}/tracking/dashboards", json=body)

    def save_dashboard(self, dashboard_id: str, **fields: Any) -> dict[str, Any]:
        """Change ``name``, ``description`` and/or ``panels`` of a dashboard."""
        return self._http.json("PUT", f"/tracking/dashboards/{dashboard_id}", json=fields)

    def delete_dashboard(self, dashboard_id: str) -> None:
        self._http.json("DELETE", f"/tracking/dashboards/{dashboard_id}")

    def dashboard_data(self, dashboard_id: str) -> dict[str, Any]:
        """The live numbers behind every panel (only runs the caller may read)."""
        return self._http.json("GET", f"/tracking/dashboards/{dashboard_id}/data")

    def create_alert_rule(
        self,
        workspace_id: str,
        name: str,
        metric_key: str,
        op: str,
        threshold: float,
        *,
        consecutive: int = 1,
        project_id: str | None = None,
        experiment_id: str | None = None,
        channels: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        """Alert when ``consecutive`` points of ``metric_key`` in a row are past ``threshold`` (op: gt, gte, lt, lte)."""
        body: dict[str, Any] = {
            "name": name,
            "metric_key": metric_key,
            "op": op,
            "threshold": threshold,
            "consecutive": consecutive,
            "channels": [dict(c) for c in channels],
        }
        if project_id:
            body["project_id"] = project_id
        if experiment_id:
            body["experiment_id"] = experiment_id
        return self._http.json("POST", f"/workspaces/{workspace_id}/tracking/alert-rules", json=body)

    def list_alert_rules(self, workspace_id: str) -> list[dict[str, Any]]:
        return self._http.json("GET", f"/workspaces/{workspace_id}/tracking/alert-rules")

    def delete_alert_rule(self, rule_id: str) -> None:
        self._http.json("DELETE", f"/tracking/alert-rules/{rule_id}")

    def list_alert_events(
        self,
        workspace_id: str,
        *,
        run_id: str | None = None,
        rule_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        params = {k: v for k, v in {"run_id": run_id, "rule_id": rule_id, "status": status}.items() if v}
        return self._http.json("GET", f"/workspaces/{workspace_id}/tracking/alert-events", params=params or None)

    def query_table(
        self,
        run_id: str,
        path: str,
        *,
        q: str | None = None,
        where: Sequence[str] = (),
        sort: str | None = None,
        desc: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Filter, sort and page a table logged in a run's files (CSV, TSV, JSON lines, ``{columns, data}``)."""
        params: dict[str, Any] = {"offset": offset, "limit": limit}
        if q:
            params["q"] = q
        if where:
            params["where"] = list(where)
        if sort:
            params["sort"] = sort
            params["desc"] = "true" if desc else "false"
        return self._http.json("GET", f"/tracking/runs/{run_id}/table/{_quote_path(path)}", params=params)

    def package_model(
        self, run_id: str, name: str, *, path: str = "model", environment_id: str | None = None
    ) -> dict[str, Any]:
        """Make the MLflow-format model folder of a run a servable model package (registers a version)."""
        body: dict[str, Any] = {"name": name, "path": path}
        if environment_id:
            body["environment_id"] = environment_id
        return self._http.json("POST", f"/tracking/runs/{run_id}/model-package", json=body)


def describe_dataset(data: Any) -> dict[str, Any]:
    """name-less description of a pandas DataFrame / numpy array / list of rows.

    ``digest`` is a sha256 over a bounded content sample (first rows) plus the shape,
    so the same data gives the same digest without reading all of a large frame.
    """
    mod = type(data).__module__.split(".")[0]
    h = hashlib.sha256()
    if mod == "pandas" and hasattr(data, "columns") and hasattr(data, "dtypes"):
        sample = data.head(1000)
        h.update(repr((tuple(map(str, data.columns)), tuple(map(str, data.dtypes)))).encode())
        h.update(sample.to_csv(index=False).encode("utf-8", "replace"))
        rows, cols = int(data.shape[0]), int(data.shape[1])
        schema = {
            "columns": [{"name": str(c), "type": str(t)} for c, t in zip(data.columns, data.dtypes)]
        }
        source_type = "pandas"
    elif mod == "numpy":
        arr = data
        flat = arr.reshape(arr.shape[0], -1)[:1000] if arr.ndim >= 1 and arr.shape[0] else arr
        h.update(repr((arr.shape, str(arr.dtype))).encode())
        h.update(flat.tobytes() if hasattr(flat, "tobytes") else b"")
        rows = int(arr.shape[0]) if arr.ndim >= 1 else 1
        cols = int(arr.shape[1]) if arr.ndim >= 2 else 1
        schema = {"columns": [{"name": "array", "type": str(arr.dtype), "shape": list(arr.shape)}]}
        source_type = "numpy"
    else:
        raise TypeError("log_input needs a pandas DataFrame, a numpy array or a dataset_id")
    return {
        "digest": h.hexdigest(),
        "source_type": source_type,
        "schema": schema,
        "profile": {"rows": rows, "cols": cols},
    }
