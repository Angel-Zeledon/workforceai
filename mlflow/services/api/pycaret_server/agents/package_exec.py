"""Agent side of model packages: serve one (answer relayed predictions) or score a file.

Serving runs in a background thread so the agent keeps claiming other work; it ends
when the server answers 410 (stopped), the heartbeat says cancel, or the agent stops.

Where the model runs:

* the package has an environment (from its training job, or chosen on import or
  when serving): that environment is built (or taken from the agent's cache, the
  same cache training jobs use) and the model runs in a worker process of it;
* no environment, but the manifest's ``requirements`` are not all met by the
  agent's own Python: a pip environment of those requirements (+ pandas) is built
  and cached the same way;
* otherwise the agent's own Python loads the model in process.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from pycaret_server.agents.train_exec import (
    WORK,
    WorkBeat,
    download,
    extract_archive,
    prepare_environment,
    upload_file,
)

_log = logging.getLogger("pycaret.agent.packages")


def package_cache() -> Path:
    d = Path(os.environ.get("MLFLOW_AGENT_PACKAGE_CACHE")
             or (Path.home() / ".cache" / "mymlflow-agent" / "packages"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def fetch_package(client: Any, pkg: dict[str, Any]) -> Path:
    """The package unpacked in a folder cached by its SHA-256 (checked after download)."""
    sha = str(pkg.get("sha256") or "")
    # INT22 integrity seam: the server's recorded SHA-256 is the only thing that
    # vouches for the bytes ``package_loader`` will unpickle, so it is required.
    if len(sha) != 64:
        raise RuntimeError("the package has no checksum, so it was not loaded")
    folder = package_cache() / sha[:32]
    if (folder / ".ready").exists():
        return folder
    shutil.rmtree(folder, ignore_errors=True)
    tmp = Path(tempfile.mkdtemp(prefix="mlflow-pkg-"))
    try:
        blob = download(client, pkg["url"], tmp / "package.bin")
        h = hashlib.sha256()
        with open(blob, "rb") as fh:
            while chunk := fh.read(1 << 20):
                h.update(chunk)
        if h.hexdigest() != sha:
            raise RuntimeError("the downloaded package does not match its checksum")
        folder.mkdir(parents=True, exist_ok=True)
        if pkg.get("archive") == "file":
            files = (pkg.get("manifest") or {}).get("files") or ["model.bin"]
            shutil.move(str(blob), str(folder / files[0]))
        else:
            extract_archive(blob, folder)
        (folder / ".ready").write_text(sha, encoding="utf-8")
        return folder
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def requirements_met(reqs: list[str]) -> bool:
    """Are all ``requirements`` installed, at a matching version, in this Python?"""
    from importlib import metadata

    for raw in reqs:
        line = str(raw).split("#", 1)[0].strip()
        if not line:
            continue
        try:
            from packaging.requirements import Requirement

            req = Requirement(line)
            name, spec = req.name, req.specifier
        except Exception:  # noqa: BLE001 - no packaging, or a line it cannot read
            name, _, ver = line.partition("==")
            name, spec = name.strip(), None
            if ver:
                try:
                    if metadata.version(name) != ver.strip():
                        return False
                except metadata.PackageNotFoundError:
                    return False
                continue
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            return False
        if spec is not None and have not in spec:
            return False
    return True


def environment_for(job: dict[str, Any]) -> dict[str, Any] | None:
    """The environment the package's model runs in; ``None`` = the agent's own Python."""
    if job.get("environment"):
        return job["environment"]
    reqs = [str(r) for r in ((job.get("package") or {}).get("manifest") or {}).get("requirements") or []]
    if not reqs or requirements_met(reqs):
        return None
    spec = "\n".join([*sorted(set(reqs)), "pandas"]) + "\n"
    return {"name": "package requirements", "version": 0, "kind": "pip", "spec": spec,
            "spec_hash": hashlib.sha256(spec.encode()).hexdigest(), "python_version": None}


class WorkerModel:
    """A model loaded by ``package_loader.py`` in another environment; one JSON line per call."""

    def __init__(self, argv: list[str]) -> None:
        self._lock = threading.Lock()
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", bufsize=1)
        first = self._read()
        if not first.get("ready"):
            self.close()
            raise RuntimeError(f"the model could not be loaded: {first.get('error') or 'worker exited'}")

    def _read(self) -> dict[str, Any]:
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        if not line:
            return {"error": "the model worker stopped"}
        return json.loads(line)

    def predict(self, frame: Any) -> list[Any]:
        rows = json.loads(frame.to_json(orient="records", date_format="iso"))
        with self._lock:
            assert self.proc.stdin is not None
            self.proc.stdin.write(json.dumps({"rows": rows}) + "\n")
            self.proc.stdin.flush()
            answer = self._read()
        if "predictions" not in answer:
            raise RuntimeError(str(answer.get("error") or "the model worker failed"))
        return list(answer["predictions"])

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            self.proc.kill()


def _worker_argv(prepared: dict[str, Any], folder: Path, manifest: dict[str, Any], gpu: bool) -> list[str]:
    import pycaret_server.agents.package_loader as loader_mod

    tools = Path(tempfile.mkdtemp(prefix="mlflow-worker-"))
    shutil.copyfile(loader_mod.__file__, tools / "package_loader.py")
    (tools / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    flag = "1" if gpu else "0"
    if prepared.get("image"):
        argv = ["docker", "run", "--rm", "-i", "-v", f"{folder}:/pkg:ro", "-v", f"{tools}:/mlw:ro"]
        if gpu:
            argv += ["--gpus", "all"]
        return [*argv, prepared["image"], "python", "/mlw/package_loader.py", "/pkg", "/mlw/manifest.json", flag]
    return [str(prepared["python"]), str(tools / "package_loader.py"), str(folder), str(tools / "manifest.json"), flag]


def open_model(client: Any, job: dict[str, Any]) -> Any:
    """Fetch the package and load it where it belongs (see the module docstring)."""
    from pycaret_server.agents.package_loader import load

    pkg = job["package"]
    folder = fetch_package(client, pkg)
    manifest = pkg.get("manifest") or {}
    gpu = bool(job.get("gpu"))
    env = environment_for(job)
    if env is None:
        return load(folder, manifest, gpu)
    prepared = prepare_environment(env, lambda line: _log.info("%s", line))
    return WorkerModel(_worker_argv(prepared, folder, manifest, gpu))


def _close(model: Any) -> None:
    close = getattr(model, "close", None)
    if callable(close):
        close()


def _finish(client: Any, job_id: str, body: dict[str, Any]) -> None:
    try:
        client.call("POST", f"{WORK}/{job_id}/finish", json=body)
    except Exception:  # noqa: BLE001
        _log.warning("could not report the end of %s", job_id, exc_info=True)


class Server(threading.Thread):
    """Serves one package until told to stop."""

    def __init__(self, client: Any, job: dict[str, Any], stop: threading.Event) -> None:
        super().__init__(daemon=True, name=f"agent-serve-{job['job_id'][:8]}")
        self.client, self.job, self.agent_stop = client, job, stop

    def run(self) -> None:
        import pandas as pd

        job_id = self.job["job_id"]
        beat = WorkBeat(self.client, job_id, float(self.job.get("heartbeat_interval_seconds") or 15))
        beat.start()
        error: str | None = None
        model: Any = None
        try:
            model = open_model(self.client, self.job)
            beat.ready = True
            beat.beat()
            while not (beat.cancelled.is_set() or self.agent_stop.is_set()):
                try:
                    r = self.client.call("POST", f"{WORK}/{job_id}/requests?wait=20")
                except Exception:  # noqa: BLE001
                    if beat.token_rejected:
                        return
                    self.agent_stop.wait(2.0)
                    continue
                if r.status_code in (404, 409, 410):
                    return
                if r.status_code != 200:
                    continue
                for req in r.json().get("requests") or []:
                    try:
                        rows = req.get("rows") or []
                        preds = model.predict(pd.DataFrame.from_records(rows))
                        answer: dict[str, Any] = {"predictions": preds}
                    except Exception as exc:  # noqa: BLE001 - one bad request never stops serving
                        answer = {"error": f"{type(exc).__name__}: {exc}"[:500]}
                    try:
                        self.client.call("POST", f"{WORK}/{job_id}/requests/{req['id']}", json=answer)
                    except Exception:  # noqa: BLE001
                        _log.warning("could not answer a prediction", exc_info=True)
        except Exception as exc:  # noqa: BLE001
            _log.exception("serving failed")
            error = f"{type(exc).__name__}: {exc}"[:500]
        finally:
            beat.stop()
            _close(model)
            if not beat.token_rejected:
                _finish(self.client, job_id, {"status": "failed", "error": error} if error
                        else {"status": "succeeded"})


def run_batch(client: Any, job: dict[str, Any]) -> str:
    """Score the input file with the package; upload the CSV with a ``prediction`` column."""
    import pandas as pd

    job_id = job["job_id"]
    beat = WorkBeat(client, job_id, float(job.get("heartbeat_interval_seconds") or 15))
    beat.start()
    tmp = Path(tempfile.mkdtemp(prefix="mlflow-batch-"))
    model: Any = None
    try:
        try:
            model = open_model(client, job)
            fmt = (job.get("input") or {}).get("format") or "csv"
            src = download(client, job["input"]["url"], tmp / f"input.{fmt}")
            if fmt == "parquet":
                frame = pd.read_parquet(src)
            elif fmt == "xlsx":
                frame = pd.read_excel(src)
            elif fmt in ("json", "jsonl"):
                frame = pd.read_json(src, lines=fmt == "jsonl")
            else:
                frame = pd.read_csv(src, sep="\t" if fmt == "tsv" else ",")
            frame = frame.head(int(job.get("max_rows") or 5_000_000))
            preds: list[Any] = []
            for start in range(0, len(frame), 10_000):
                if beat.cancelled.is_set():
                    return "cancelled"
                preds.extend(model.predict(frame.iloc[start:start + 10_000]))
            frame["prediction"] = [p if not isinstance(p, list) or len(p) != 1 else p[0] for p in preds]
            out = tmp / "scores.csv"
            frame.to_csv(out, index=False)
            upload_file(client, job["uploads"]["output"]["url"], out)
        except Exception as exc:  # noqa: BLE001
            _log.exception("batch scoring failed")
            _finish(client, job_id, {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:500]})
            return "failed"
        _finish(client, job_id, {"status": "succeeded", "rows": int(len(frame))})
        return "succeeded"
    finally:
        beat.stop()
        _close(model)
        shutil.rmtree(tmp, ignore_errors=True)


__all__ = ["Server", "fetch_package", "run_batch"]
