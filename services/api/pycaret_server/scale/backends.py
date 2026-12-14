"""Execution backends: where independent units of work (partitions, trials) run.

One small interface for every place that fans work out:

* :class:`LocalBackend` — a thread pool in this process (``scale_local_parallelism``);
* :class:`QueueBackend` — the Redis job queue and its workers (the default
  production path; units are Job rows, so this backend only describes it);
* :class:`RayBackend` — an existing Ray cluster (``scale_ray_address``,
  ``pycaret-server[scale-ray]``);
* :class:`DaskBackend` — an existing Dask cluster (``scale_dask_scheduler``,
  ``pycaret-server[scale-distributed]``).

``map_predict`` is the batch-scoring entry point: pickled model bytes and
Parquet partitions in, Parquet predictions out (a pure function,
:func:`scale.batch.predict_bytes`), so a cluster needs this package installed
but no database, object store or credentials. ``map`` is the generic form the
hyperparameter-search branch can use as its trial launcher
(``TrialLauncher``): ``fn`` must be importable on the workers.

Remote workers must run the same image (same Python, scikit-learn and model
libraries) as the server, as for compute agents.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

from pycaret_server.scale.errors import ScaleError


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


class ExecutionBackend(Protocol):
    name: str

    def check(self) -> None:
        """Raise a coded ``ScaleError`` when the backend cannot run work now."""

    def describe(self) -> dict[str, Any]:
        """``{name, available, detail}`` for the UI."""

    def map(self, fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
        """``[fn(x) for x in items]`` on the backend; an exception is returned in place."""

    def map_predict(self, model_blob: bytes, inputs: list[bytes]) -> list[Any]:
        """Parquet predictions per Parquet input (exceptions returned in place)."""


def _unavailable(name: str, extra: str) -> ScaleError:
    return ScaleError(
        "scale_backend_unavailable",
        f"The {name} backend is not available on this server ({extra}).",
        status=501,
        backend=name,
    )


def _not_configured(name: str) -> ScaleError:
    return ScaleError(
        "scale_backend_not_configured",
        f"No {name} cluster is configured on this server.",
        status=409,
        backend=name,
    )


class LocalBackend:
    name = "local"

    def check(self) -> None:
        return None

    def describe(self) -> dict[str, Any]:
        n = int(_settings().scale_local_parallelism)
        return {"name": self.name, "available": True, "detail": f"{n} threads on the server"}

    def map(self, fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
        def safe(x: Any) -> Any:
            try:
                return fn(x)
            except Exception as exc:  # noqa: BLE001 - returned in place
                return exc

        with ThreadPoolExecutor(max_workers=int(_settings().scale_local_parallelism)) as ex:
            return list(ex.map(safe, list(items)))

    def map_predict(self, model_blob: bytes, inputs: list[bytes]) -> list[Any]:
        from pycaret_server.scale.batch import predict_bytes

        return self.map(lambda blob: predict_bytes(model_blob, blob), inputs)


class QueueBackend(LocalBackend):
    """The job queue: partitions become ``scale_batch_partition`` jobs (see ``scale.batch``)."""

    name = "queue"

    def describe(self) -> dict[str, Any]:
        s = _settings()
        redis = s.runs_backend == "redis"
        return {
            "name": self.name,
            "available": True,
            "detail": "queue workers" if redis else "the server's own threads (no queue configured)",
        }


class RayBackend:
    name = "ray"

    def _ray(self) -> Any:
        try:
            import ray
        except ImportError as exc:
            raise _unavailable("ray", "install pycaret-server[scale-ray]") from exc
        return ray

    def check(self) -> None:
        if not _settings().scale_ray_address:
            raise _not_configured("ray")
        self._ray()

    def describe(self) -> dict[str, Any]:
        try:
            self.check()
            return {"name": self.name, "available": True, "detail": "Ray cluster"}
        except ScaleError as exc:
            return {"name": self.name, "available": False, "detail": exc.code}

    def _init(self) -> Any:
        self.check()
        ray = self._ray()
        if not ray.is_initialized():
            ray.init(address=_settings().scale_ray_address, ignore_reinit_error=True,
                     log_to_driver=False)
        return ray

    def map(self, fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
        ray = self._init()
        remote = ray.remote(fn)
        refs = [remote.remote(x) for x in items]
        out: list[Any] = []
        for ref in refs:
            try:
                out.append(ray.get(ref))
            except Exception as exc:  # noqa: BLE001 - returned in place
                out.append(exc)
        return out

    def map_predict(self, model_blob: bytes, inputs: list[bytes]) -> list[Any]:
        from pycaret_server.scale.batch import predict_bytes

        ray = self._init()
        model_ref = ray.put(model_blob)
        task = ray.remote(predict_bytes)
        refs = [task.remote(model_ref, blob) for blob in inputs]
        out: list[Any] = []
        for ref in refs:
            try:
                out.append(ray.get(ref))
            except Exception as exc:  # noqa: BLE001
                out.append(exc)
        return out


class DaskBackend:
    name = "dask"

    def _client(self) -> Any:
        if not _settings().scale_dask_scheduler:
            raise _not_configured("dask")
        try:
            from dask.distributed import Client
        except ImportError as exc:
            raise _unavailable("dask", "install pycaret-server[scale-distributed]") from exc
        return Client(_settings().scale_dask_scheduler, timeout="30s", set_as_default=False)

    def check(self) -> None:
        if not _settings().scale_dask_scheduler:
            raise _not_configured("dask")
        try:
            import dask.distributed  # noqa: F401
        except ImportError as exc:
            raise _unavailable("dask", "install pycaret-server[scale-distributed]") from exc

    def describe(self) -> dict[str, Any]:
        try:
            self.check()
            return {"name": self.name, "available": True, "detail": "Dask cluster"}
        except ScaleError as exc:
            return {"name": self.name, "available": False, "detail": exc.code}

    def _gather(self, client: Any, futures: list[Any]) -> list[Any]:
        out: list[Any] = []
        for f in futures:
            try:
                out.append(f.result())
            except Exception as exc:  # noqa: BLE001
                out.append(exc)
        return out

    def map(self, fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
        client = self._client()
        try:
            return self._gather(client, client.map(fn, list(items), pure=False))
        finally:
            client.close()

    def map_predict(self, model_blob: bytes, inputs: list[bytes]) -> list[Any]:
        from pycaret_server.scale.batch import predict_bytes

        client = self._client()
        try:
            [model_f] = client.scatter([model_blob], broadcast=True)
            futures = [client.submit(predict_bytes, model_f, blob, pure=False) for blob in inputs]
            return self._gather(client, futures)
        finally:
            client.close()


_BACKENDS: dict[str, ExecutionBackend] = {
    "local": LocalBackend(),
    "auto": QueueBackend(),
    "queue": QueueBackend(),
    "ray": RayBackend(),
    "dask": DaskBackend(),
}


def get_backend(name: str) -> ExecutionBackend:
    b = _BACKENDS.get(name)
    if b is None:
        raise ScaleError(
            "scale_backend_unknown", f"Unknown execution backend {name!r}.", backend=str(name)[:20]
        )
    return b


def register_backend(name: str, backend: ExecutionBackend) -> None:
    """Add or replace a backend (tests; a future Kubernetes backend)."""
    _BACKENDS[name] = backend


def catalogue() -> list[dict[str, Any]]:
    return [_BACKENDS[n].describe() for n in ("queue", "ray", "dask")]
