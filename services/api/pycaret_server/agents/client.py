"""The agent loop: ``pycaret-server agent`` (``docker run ... <image> agent``).

Outbound HTTPS only. Configuration comes from the environment:

* ``MLFLOW_AGENT_URL``    the mymlflow address, e.g. ``https://mymlflow.com``
* ``MLFLOW_AGENT_TOKEN``  the agent token shown when the agent was added
* ``MLFLOW_AGENT_UPLOAD_MODEL``  ``0`` to keep the trained model on this machine only
* ``MLFLOW_AGENT_MODEL_DIR``     keep a copy of every trained model in this folder
* ``MLFLOW_AGENT_CAPABILITIES``  work beyond AutoML trials, default ``custom_train,pkg_serve``
  (training jobs from code; serving model packages); empty to run trials only
* ``MLFLOW_AGENT_ADVERTISE_ADDR``  address other agents reach this one on (multi-machine jobs)
* ``MLFLOW_AGENT_ENV_CACHE``     where job environments (virtualenvs, conda) are cached
* ``MLFLOW_AGENT_DOCKER``        ``1`` to allow jobs that run in a container image
* ``MLFLOW_AGENT_IDLE_EXIT_SECONDS``  exit after this long without work (pool nodes scale to zero)
* ``MLFLOW_AGENT_POOL_NODE``     ``1`` on a node the platform launched (a stop is reported as preemption)

The loop: say hello (hardware), long-poll for a job, download its data from the
signed URL, train, upload the result, repeat. A heartbeat thread keeps the job's
lease alive and learns about a cancel. Network errors back off and retry; a 401
(token revoked or rotated) ends the process with exit code 2.
"""

from __future__ import annotations

import io
import logging
import os
import platform
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

_log = logging.getLogger("pycaret.agent")

EXIT_OK = 0
EXIT_BAD_TOKEN = 2
EXIT_BAD_CONFIG = 3


class TokenRejected(Exception):
    """The server answered 401: the token is revoked, rotated away or wrong."""


def collect_info() -> dict[str, Any]:
    """Hardware and software facts the UI shows next to the agent."""
    from pycaret_server import __version__

    ram_gb = None
    try:
        import psutil

        ram_gb = round(psutil.virtual_memory().total / 1024**3, 1)
    except Exception:  # noqa: BLE001
        try:
            ram_gb = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3, 1)
        except Exception:  # noqa: BLE001
            pass
    gpus: list[dict[str, Any]] = []
    try:
        from pycaret_server.runtime import detect_gpus

        inv = detect_gpus()
        if inv.available:
            gpus = [{"name": str(n), "memory_gb": None} for n in (inv.devices or [])]
    except Exception:  # noqa: BLE001
        pass
    frameworks: dict[str, bool] = {}
    try:
        from pycaret.deep import _availability as av

        frameworks = {"torch": bool(av.torch_available()), "keras": bool(av.keras_available())}
    except Exception:  # noqa: BLE001
        pass
    frameworks["scale_v1"] = True  # can score partitions of a large dataset (/agent/scale/*)
    frameworks["science_v1"] = True  # can run science sweep points (/agent/science/*)
    repro: dict[str, Any] = {}
    try:
        from pycaret_server.repro import fingerprint as fp

        repro = {
            "python": platform.python_version(),
            "packages": fp.pip_freeze(),
            "image_digest": fp.container_digest() or "",
        }
    except Exception:  # noqa: BLE001
        pass
    return {
        **repro,
        "version": __version__,
        "os": f"{platform.system()} {platform.release()}"[:64],
        "hostname": platform.node()[:64],
        "cpu_count": os.cpu_count() or 0,
        "ram_gb": ram_gb,
        "gpus": gpus,
        "frameworks": frameworks,
        "capabilities": capabilities(),
        "advertise_addr": (os.environ.get("MLFLOW_AGENT_ADVERTISE_ADDR") or "").strip()[:255] or None,
    }


def capabilities() -> list[str]:
    raw = os.environ.get("MLFLOW_AGENT_CAPABILITIES")
    if raw is None:
        raw = "custom_train,pkg_serve"
    return sorted({c.strip() for c in raw.split(",") if c.strip() in ("custom_train", "pkg_serve")})


class AgentClient:
    """Thin wrapper over an ``httpx.Client`` (a Starlette ``TestClient`` works too)."""

    def __init__(self, http: Any, token: str) -> None:
        self.http = http
        self.headers = {"Authorization": f"Bearer {token}"}

    def call(self, method: str, url: str, **kw: Any) -> Any:
        headers = {**self.headers, **(kw.pop("headers", None) or {})}
        r = self.http.request(method, url, headers=headers, **kw)
        if r.status_code == 401:
            raise TokenRejected()
        return r


def _check(r: Any, what: str) -> Any:
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except Exception:  # noqa: BLE001
            detail = r.text[:200]
        raise RuntimeError(f"{what}: HTTP {r.status_code} {detail}")
    return r


class Heartbeat(threading.Thread):
    """Keeps a job's lease alive, flushes events, and notices a cancel."""

    def __init__(self, client: AgentClient, job_id: str, interval: float, logger: Any) -> None:
        super().__init__(daemon=True, name="agent-heartbeat")
        self.client, self.job_id, self.interval, self.logger = client, job_id, interval, logger
        self.cancelled = threading.Event()
        self._halt = threading.Event()
        self.token_rejected = False

    def run(self) -> None:
        while not self._halt.wait(self.interval):
            try:
                self.flush_events()
                r = self.client.call(
                    "POST", f"/api/v1/agent/jobs/{self.job_id}/heartbeat", json={}
                )
                if r.status_code == 200 and r.json().get("cancel"):
                    self.cancelled.set()
            except TokenRejected:
                self.token_rejected = True
                self.cancelled.set()
                return
            except Exception:  # noqa: BLE001 - a missed beat is retried at the next tick
                _log.warning("heartbeat failed", exc_info=True)

    def flush_events(self) -> None:
        batch = self.logger.drain()
        if not batch:
            return
        try:
            self.client.call("POST", f"/api/v1/agent/jobs/{self.job_id}/events", json={"events": batch})
        except TokenRejected:
            raise
        except Exception:  # noqa: BLE001
            _log.warning("could not send events", exc_info=True)

    def stop(self) -> None:
        self._halt.set()


def _safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)[:80]


def process_job(client: AgentClient, job: dict[str, Any], *, upload_model: bool = True, want_onnx: bool = True,
                model_dir: str | None = None, heartbeat_interval: float | None = None) -> str:
    """Run one claimed job end to end; returns ``succeeded`` | ``failed`` | ``cancelled``."""
    if job.get("kind") == "hpo_worker":
        from pycaret_server.agents.hpo_worker import process_hpo_job

        return process_hpo_job(client, job, heartbeat_interval=heartbeat_interval)

    import pandas as pd

    from pycaret_server.agents.runner import BufferLogger, TrainResult, train_job

    job_id = job["job_id"]
    logger = BufferLogger()
    beat = Heartbeat(
        client, job_id, heartbeat_interval or float(job.get("heartbeat_interval_seconds") or 15), logger
    )
    beat.start()
    try:
        frame = None
        if job.get("data"):
            r = _check(client.call("GET", job["data"]["url"]), "download the data")
            frame = pd.read_csv(io.BytesIO(r.content))
        try:
            result = train_job(job, frame, logger, want_onnx=want_onnx)
        except Exception as exc:  # noqa: BLE001 - report it, never leave the job hanging
            _log.exception("training crashed")
            result = TrainResult({"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:2000]})
        beat.flush_events()
        if beat.cancelled.is_set():
            if beat.token_rejected:
                raise TokenRejected()
            return "cancelled"
        body = dict(result.body)
        artifacts: dict[str, Any] = {}
        if body.get("status") == "succeeded":
            if model_dir and result.model_bytes:
                d = Path(model_dir)
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{_safe_name(job['model_id'])}-{job_id[:8]}.pkl").write_bytes(result.model_bytes)
            if upload_model and result.model_bytes:
                artifacts["model"] = _upload(client, job["uploads"]["model"]["url"], result.model_bytes)
            if result.onnx_bytes:
                artifacts["onnx"] = _upload(client, job["uploads"]["onnx"]["url"], result.onnx_bytes)
        body["artifacts"] = artifacts
        r = client.call("POST", f"/api/v1/agent/jobs/{job_id}/finish", json=body)
        if r.status_code == 409:  # lost the job (requeued / cancelled meanwhile): drop the result
            return "cancelled"
        _check(r, "send the result")
        return str(body["status"])
    finally:
        beat.stop()


def process_science_task(client: AgentClient, task: dict[str, Any]) -> str:
    """Run one leased sweep point in the bounded science child and post its metrics."""
    from pycaret_server.science.errors import ToolError
    from pycaret_server.science.runner import run_tool

    base = f"/api/v1/agent/science/tasks/{task['task_id']}"
    stop = threading.Event()

    def beat() -> None:
        interval = float(task.get("heartbeat_interval_seconds") or 15)
        while not stop.wait(interval):
            try:
                client.call("POST", f"{base}/heartbeat")
            except Exception:  # noqa: BLE001 - a missed beat is retried at the next tick
                _log.warning("science heartbeat failed", exc_info=True)

    threading.Thread(target=beat, daemon=True, name="agent-science-heartbeat").start()
    try:
        try:
            res = run_tool(task["tool"], task["params"], seconds=int(task.get("seconds") or 20))
            client.call("POST", f"{base}/result", json={"metrics": res["metrics"]})
            return "succeeded"
        except ToolError as exc:
            client.call("POST", f"{base}/fail", json={"code": exc.code, "detail": exc.en, "detail_es": exc.es})
            return "failed"
        except TokenRejected:
            raise
        except Exception as exc:  # noqa: BLE001 - never leave the lease hanging
            _log.exception("science task crashed")
            client.call("POST", f"{base}/fail", json={"detail": f"{type(exc).__name__}"[:200], "detail_es": f"{type(exc).__name__}"[:200]})
            return "failed"
    finally:
        stop.set()


def process_scale_task(client: AgentClient, task: dict[str, Any]) -> str:
    """Score one leased partition: download rows and model, predict, upload Parquet."""
    from pycaret_server.scale.batch import predict_bytes

    task_id = task["task_id"]
    base = f"/api/v1/agent/scale/tasks/{task_id}"
    stop = threading.Event()

    def beat() -> None:
        interval = float(task.get("heartbeat_interval_seconds") or 15)
        while not stop.wait(interval):
            try:
                client.call("POST", f"{base}/heartbeat")
            except Exception:  # noqa: BLE001 - a missed beat is retried at the next tick
                _log.warning("scale heartbeat failed", exc_info=True)

    t = threading.Thread(target=beat, daemon=True, name="agent-scale-heartbeat")
    t.start()
    try:
        try:
            rows = _check(client.call("GET", f"{base}/input"), "download the partition").content
            model = _check(client.call("GET", f"{base}/model"), "download the model").content
            out = predict_bytes(model, rows)
        except TokenRejected:
            raise
        except Exception as exc:  # noqa: BLE001 - report it, never leave the lease hanging
            _log.exception("scoring crashed")
            client.call("POST", f"{base}/fail", json={"message": f"{type(exc).__name__}: {exc}"[:900]})
            return "failed"
        r = client.call(
            "PUT", f"{base}/output", content=out, headers={"Content-Type": "application/octet-stream"}
        )
        if r.status_code == 404:  # lease lost: the partition was requeued meanwhile
            return "cancelled"
        _check(r, "send the predictions")
        return "succeeded"
    finally:
        stop.set()


def _upload(client: AgentClient, url: str, blob: bytes) -> dict[str, Any]:
    r = _check(
        client.call("PUT", url, content=blob, headers={"Content-Type": "application/octet-stream"}),
        "upload a file",
    )
    return {"artifact_id": r.json()["artifact_id"]}


def run_agent(
    base_url: str,
    token: str,
    *,
    http: Any = None,
    once: bool = False,
    stop: threading.Event | None = None,
    wait_seconds: int | None = None,
    upload_model: bool = True,
    model_dir: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
    heartbeat_interval: float | None = None,
) -> int:
    """Connect, then claim and train jobs until stopped. Returns a process exit code."""
    import httpx

    stop = stop or threading.Event()
    http = http or httpx.Client(base_url=base_url.rstrip("/"), timeout=httpx.Timeout(60.0, read=90.0))
    client = AgentClient(http, token)
    backoff = 1.0
    hello = None
    while hello is None and not stop.is_set():
        try:
            r = client.call("POST", "/api/v1/agent/hello", json=collect_info())
            _check(r, "connect")
            hello = r.json()
            _log.info("connected as %s (workspace %s)", hello["name"], hello["workspace_id"])
        except TokenRejected:
            _log.error("the agent token was rejected: it may be revoked or replaced")
            return EXIT_BAD_TOKEN
        except Exception as exc:  # noqa: BLE001
            _log.warning("cannot reach the server (%s); retrying in %.0fs", exc, backoff)
            if once:
                return 1
            sleep(backoff)
            backoff = min(30.0, backoff * 2)
    backoff = 1.0
    servers: list[threading.Thread] = []
    if os.environ.get("MLFLOW_AGENT_NOTEBOOKS", "").strip().lower() in ("1", "true", "yes"):
        from pycaret_server.agents.notebook_host import NotebookHost

        host = NotebookHost(client, api_url=base_url)
        threading.Thread(target=host.loop, args=(stop,), name="notebook-host", daemon=True).start()
        _log.info("notebook servers and jobs enabled on this agent")
    idle_exit = _idle_exit_seconds()
    last_work = time.monotonic()
    while not stop.is_set():
        try:
            cr = client.call("POST", "/api/v1/agent/science/claim")
            if cr.status_code == 200:
                sci_task = cr.json()
                _log.info("science point %s of sweep %s", sci_task["index"], sci_task["sweep_id"])
                _log.info("science point %s", process_science_task(client, sci_task))
                backoff = 1.0
                if once:
                    return EXIT_OK
                continue
            sr = client.call("POST", "/api/v1/agent/scale/claim")
            if sr.status_code == 200:
                scale_task = sr.json()
                _log.info("partition %s of batch %s", scale_task["index"], scale_task["batch_id"])
                _log.info("partition %s", process_scale_task(client, scale_task))
                backoff = 1.0
                if once:
                    return EXIT_OK
                continue
            wait = wait_seconds if wait_seconds is not None else int(hello["long_poll_seconds"])
            r = client.call("POST", f"/api/v1/agent/claim?wait={wait}")
            if r.status_code == 204:
                if once:
                    return EXIT_OK
                if idle_exit and not [t for t in servers if t.is_alive()] and time.monotonic() - last_work > idle_exit:
                    _log.info("no work for %ss: exiting (scale to zero)", idle_exit)
                    return EXIT_OK
                continue
            last_work = time.monotonic()
            _check(r, "ask for work")
            job = r.json()
            kind = job.get("kind") or "trial"
            _log.info("job %s: %s", job["job_id"], job.get("model_id") or kind)
            if kind == "custom_train":
                from pycaret_server.agents.train_exec import run_training

                outcome = run_training(client, job, base_url, stop=stop)
            elif kind == "pkg_serve":
                from pycaret_server.agents.package_exec import Server

                servers = [t for t in servers if t.is_alive()]
                srv = Server(client, job, stop)
                srv.start()
                servers.append(srv)
                outcome = "serving"
            elif kind == "pkg_batch":
                from pycaret_server.agents.package_exec import run_batch

                outcome = run_batch(client, job)
            else:
                outcome = process_job(
                    client, job, upload_model=upload_model, model_dir=model_dir,
                    want_onnx=bool(hello.get("onnx_upload", True)),
                    heartbeat_interval=heartbeat_interval,
                )
            _log.info("job %s %s", job["job_id"], outcome)
            last_work = time.monotonic()
            backoff = 1.0
            if once:
                return EXIT_OK
        except TokenRejected:
            _log.error("the agent token was rejected: it may be revoked or replaced")
            return EXIT_BAD_TOKEN
        except Exception as exc:  # noqa: BLE001
            _log.warning("agent loop error (%s); retrying in %.0fs", exc, backoff)
            if once:
                return 1
            sleep(backoff)
            backoff = min(30.0, backoff * 2)
    return EXIT_OK


def cluster_internal_url(url: str) -> bool:
    """A plain ``http://`` Service address inside the cluster, accepted on pool nodes only.

    The platform launched the node next to the API; the traffic stays on the cluster network
    (``name``, ``*.svc`` or ``*.svc.cluster.local``).
    """
    from urllib.parse import urlparse

    if os.environ.get("MLFLOW_AGENT_POOL_NODE", "").strip() != "1":
        return False
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "http" or not host:
        return False
    return "." not in host or host.endswith((".svc", ".svc.cluster.local"))


def _idle_exit_seconds() -> float:
    try:
        v = float(os.environ.get("MLFLOW_AGENT_IDLE_EXIT_SECONDS") or 0)
    except ValueError:
        return 0.0
    return v if v > 0 else 0.0


def insecure_url(url: str) -> bool:
    """True for a plain ``http://`` address that is not this machine (the token would travel in clear)."""
    from urllib.parse import urlparse

    u = urlparse(url)
    if u.scheme == "https":
        return False
    return not (u.scheme == "http" and (u.hostname or "") in ("localhost", "127.0.0.1", "::1"))


def _token_from_env() -> str:
    """``MLFLOW_AGENT_TOKEN``, or the first line of the file ``MLFLOW_AGENT_TOKEN_FILE`` names."""
    token = os.environ.get("MLFLOW_AGENT_TOKEN") or os.environ.get("PYCARET_AGENT_TOKEN") or ""
    path = os.environ.get("MLFLOW_AGENT_TOKEN_FILE")
    if not token and path:
        try:
            token = Path(path).read_text(encoding="utf-8").strip().splitlines()[0]
        except (OSError, IndexError):
            token = ""
    return token


def main_from_env(once: bool = False) -> int:
    """Entry point of ``pycaret-server agent``."""
    import signal

    logging.basicConfig(level=logging.INFO, format="%(asctime)s agent %(levelname)s %(message)s")
    url = os.environ.get("MLFLOW_AGENT_URL") or os.environ.get("PYCARET_AGENT_URL") or ""
    token = _token_from_env()
    if not url or not token:
        print("MLFLOW_AGENT_URL and MLFLOW_AGENT_TOKEN must be set.", flush=True)
        return EXIT_BAD_CONFIG
    if insecure_url(url) and not cluster_internal_url(url):
        print("MLFLOW_AGENT_URL must start with https:// (the token would be sent in clear).", flush=True)
        return EXIT_BAD_CONFIG
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: stop.set())
        except ValueError:  # not the main thread
            pass
    upload = os.environ.get("MLFLOW_AGENT_UPLOAD_MODEL", "1").strip().lower() not in ("0", "false", "no")
    return run_agent(
        url, token, once=once, stop=stop, upload_model=upload,
        model_dir=os.environ.get("MLFLOW_AGENT_MODEL_DIR") or None,
    )
