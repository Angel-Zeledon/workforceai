"""Agent side of model packages: serve one (answer relayed predictions) or score a file.

Serving runs in a background thread so the agent keeps claiming other work; it ends
when the server answers 410 (stopped), the heartbeat says cancel, or the agent stops.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any

from pycaret_server.agents.train_exec import WORK, WorkBeat, download, extract_archive, upload_file

_log = logging.getLogger("pycaret.agent.packages")


def package_cache() -> Path:
    d = Path(os.environ.get("MLFLOW_AGENT_PACKAGE_CACHE")
             or (Path.home() / ".cache" / "mymlflow-agent" / "packages"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def fetch_package(client: Any, pkg: dict[str, Any]) -> Path:
    """The package unpacked in a folder cached by its SHA-256 (checked after download)."""
    sha = str(pkg.get("sha256") or "")
    folder = package_cache() / (sha[:32] or "nosha")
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
        if sha and h.hexdigest() != sha:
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


def _load(client: Any, job: dict[str, Any]) -> Any:
    from pycaret_server.agents.package_loader import load

    pkg = job["package"]
    folder = fetch_package(client, pkg)
    return load(folder, pkg.get("manifest") or {}, bool(job.get("gpu")))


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
        try:
            model = _load(self.client, self.job)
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
    try:
        try:
            model = _load(client, job)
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
        shutil.rmtree(tmp, ignore_errors=True)


__all__ = ["Server", "fetch_package", "run_batch"]
