"""Agent side of a training job: fetch the code, build the environment, run the command.

Runs on the user's own machine (the compute agent), never on the server. One node of
a job per call. The steps:

1. a fresh work folder: ``code/`` (git clone or the uploaded archive, extracted safely),
   ``inputs/`` (one file per declared input), ``output/`` (what the code writes);
2. the environment: the agent's own Python, a cached virtualenv (pip), a cached conda
   prefix (conda) or a container image (only with ``MLFLOW_AGENT_DOCKER=1``);
3. the command, with ``MLFLOW_*`` / ``HP_*`` variables and, for ``torchrun``, the
   rendezvous variables; stdout / stderr stream to the server;
4. a heartbeat thread keeps the lease and stops the process on cancel; the timeout
   from the server ends it too;
5. on success, rank 0 uploads ``output/`` as a package when it holds a
   ``mymlflow-package.json`` manifest.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

_log = logging.getLogger("pycaret.agent.train")

WORK = "/api/v1/agent/work"
MANIFEST = "mymlflow-package.json"
_MAX_EXTRACT = 2 * 1024**3
_LOG_BATCH = 200


class JobStopped(Exception):
    """Cancelled from the server, timed out, or the token was rejected."""


# ------------------------------------------------------------------ archives


def _safe(name: str) -> str | None:
    from pycaret_server.dltrain.package import safe_relpath

    return safe_relpath(name)


def extract_archive(data_path: Path, dest: Path, *, max_bytes: int = _MAX_EXTRACT) -> None:
    """Unpack a zip / tar(.gz) into ``dest``: no absolute paths, no ``..``, no links, bounded."""
    dest.mkdir(parents=True, exist_ok=True)
    total = 0
    with open(data_path, "rb") as fh:
        head = fh.read(2)
    if head == b"PK":
        with zipfile.ZipFile(data_path) as zf:
            for zi in zf.infolist():
                rel = _safe(zi.filename)
                if rel is None:
                    raise ValueError(f"unsafe path in archive: {zi.filename!r}")
                if (zi.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("links are not allowed in the archive")
                target = dest / rel
                if zi.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                total += zi.file_size
                if total > max_bytes:
                    raise ValueError("the archive is too large once unpacked")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(zi) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
        return
    with tarfile.open(data_path, mode="r:*") as tf:
        for m in tf:
            rel = _safe(m.name)
            if rel is None or not (m.isfile() or m.isdir()):
                raise ValueError(f"unsafe entry in archive: {m.name!r}")
            target = dest / rel
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            total += m.size
            if total > max_bytes:
                raise ValueError("the archive is too large once unpacked")
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(m)
            if src is None:
                continue
            with src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)


def tar_folder(folder: Path, out_path: Path) -> int:
    """A gzip tar of ``folder``'s contents (paths relative to it); regular files only."""
    with tarfile.open(out_path, "w:gz") as tf:
        for p in sorted(folder.rglob("*")):
            if p.is_symlink():
                continue
            if p.is_file():
                tf.add(p, arcname=p.relative_to(folder).as_posix(), recursive=False)
    return out_path.stat().st_size


# ------------------------------------------------------------------ download


def download(client: Any, url: str, dest: Path) -> Path:
    """Stream a signed download into ``dest``."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    http = client.http
    if hasattr(http, "stream"):
        with http.stream("GET", url, headers=client.headers) as r:
            if r.status_code == 401:
                from pycaret_server.agents.client import TokenRejected

                raise TokenRejected()
            if r.status_code >= 400:
                raise RuntimeError(f"download failed: HTTP {r.status_code}")
            with open(dest, "wb") as out:
                for chunk in r.iter_bytes():
                    out.write(chunk)
        return dest
    r = client.call("GET", url)
    if r.status_code >= 400:
        raise RuntimeError(f"download failed: HTTP {r.status_code}")
    dest.write_bytes(r.content)
    return dest


def upload_file(client: Any, url: str, path: Path) -> dict[str, Any]:
    size = path.stat().st_size
    with open(path, "rb") as fh:
        r = client.call(
            "PUT", url, content=fh if size > (8 << 20) else fh.read(),
            headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)},
        )
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except Exception:  # noqa: BLE001
            detail = r.text[:200]
        raise RuntimeError(f"upload failed: HTTP {r.status_code} {detail}")
    return r.json()


# --------------------------------------------------------------- environment


def env_cache_dir() -> Path:
    d = Path(os.environ.get("MLFLOW_AGENT_ENV_CACHE") or (Path.home() / ".cache" / "mymlflow-agent" / "envs"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _venv_python(prefix: Path) -> Path:
    return prefix / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def prepare_environment(env: dict[str, Any] | None, log: Any, runner: Any = None) -> dict[str, Any]:
    """``{"python", "image", "path_prefix", "image_info"}``; cached by spec hash.

    ``image_info`` (ref, digest, source, ...) is set whenever the job runs in a container image:
    an ``image`` environment, or a pip / conda one with ``MLFLOW_AGENT_BUILD_IMAGES=1``.
    """
    from pycaret_server.agents import env_image

    if not env:
        return {"python": sys.executable, "image": None, "path_prefix": None, "image_info": None}
    kind = env.get("kind")
    run = runner or env_image.run_docker
    if kind == "image":
        if os.environ.get("MLFLOW_AGENT_DOCKER", "").strip() != "1":
            raise RuntimeError(
                "this job runs in a container image; start the agent with MLFLOW_AGENT_DOCKER=1 "
                "and access to a Docker daemon"
            )
        ref = str(env.get("spec") or "").strip()
        if not env_image.IMAGE_RE.fullmatch(ref) or ref.startswith("-"):
            raise RuntimeError("the environment's image name is not valid")
        info = env_image.resolve_image(ref, log, run)
        return {"python": None, "image": ref, "path_prefix": None, "image_info": info}
    if kind in ("pip", "conda") and env_image.enabled():
        registry = env.get("registry") if isinstance(env.get("registry"), dict) else None
        if registry:
            log = env_image.scrubbing(log, [str(registry.get("password") or "")])
        info = env_image.build_environment_image(env, log, run, registry=registry)
        report = env_image.apply_retention(registry, log) if registry else {}
        return {"python": None, "image": info["ref"], "path_prefix": None, "image_info": info,
                "registry_report": report}
    prefix = env_cache_dir() / f"{kind}-{env.get('spec_hash') or 'x'}"
    ready = prefix / ".mymlflow-ready"
    if ready.exists():
        log(f"[agent] environment {env.get('name')} v{env.get('version')} from cache")
    else:
        if prefix.exists():
            shutil.rmtree(prefix, ignore_errors=True)
        log(f"[agent] building environment {env.get('name')} v{env.get('version')} ({kind})")
        spec_file = Path(tempfile.mkdtemp(prefix="mlflow-env-")) / ("requirements.txt" if kind == "pip" else "environment.yml")
        spec_file.write_text(str(env.get("spec") or ""), encoding="utf-8")
        if kind == "pip":
            _run_logged([sys.executable, "-m", "venv", str(prefix)], log)
            py = _venv_python(prefix)
            _run_logged([str(py), "-m", "pip", "install", "--upgrade", "pip"], log)
            if spec_file.read_text(encoding="utf-8").strip():
                _run_logged([str(py), "-m", "pip", "install", "-r", str(spec_file)], log)
        elif kind == "conda":
            conda = shutil.which("conda") or shutil.which("mamba") or shutil.which("micromamba")
            if not conda:
                raise RuntimeError("this job needs conda, which is not installed on this agent")
            _run_logged([conda, "env", "create", "-y", "-p", str(prefix), "-f", str(spec_file)], log)
        else:
            raise RuntimeError(f"unknown environment kind {kind!r}")
        ready.write_text(json.dumps({"spec_hash": env.get("spec_hash"), "at": time.time()}), encoding="utf-8")
    py = _venv_python(prefix)
    return {"python": str(py), "image": None, "path_prefix": str(py.parent), "image_info": None}


def _run_logged(cmd: list[str], log: Any) -> None:
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    assert p.stdout is not None
    for line in p.stdout:
        log(line.rstrip()[:4000])
    if p.wait() != 0:
        raise RuntimeError(f"environment build failed: {' '.join(cmd[:4])} exited with {p.returncode}")


# ------------------------------------------------------------------- command


def _hp_name(k: str) -> str:
    return "HP_" + re.sub(r"[^A-Za-z0-9]+", "_", k).upper().strip("_")


def job_environment(job: dict[str, Any], base_url: str, dirs: dict[str, Path]) -> dict[str, str]:
    """The variables the user's code sees (on top of a minimal copy of the agent's)."""
    keep = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "USERPROFILE",
            "CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES", "LD_LIBRARY_PATH", "HF_HOME",
            "TRANSFORMERS_CACHE", "PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL", "HTTPS_PROXY", "HTTP_PROXY",
            "NO_PROXY", "CONDA_EXE")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    hp = job.get("hyperparameters") or {}
    env.update({k: str(v) for k, v in (job.get("env") or {}).items()})
    env.update({_hp_name(k): str(v) for k, v in hp.items()})
    env.update(job.get("connections") or {})
    tracking = job.get("tracking") or {}
    env.update({
        "MLFLOW_TRACKING_URL": base_url.rstrip("/"),
        "MLFLOW_RUN_ID": str(tracking.get("run_id") or ""),
        "MLFLOW_TRACKING_TOKEN": str(tracking.get("token") or ""),
        "MLFLOW_OUTPUT_DIR": str(dirs["output"]),
        "MLFLOW_INPUT_DIR": str(dirs["inputs"]),
        "MLFLOW_HYPERPARAMETERS": json.dumps(hp),
        "MLFLOW_TRAINING_JOB_ID": str(job.get("training_job_id") or ""),
        "MLFLOW_NODE_RANK": str(job.get("node_rank") or 0),
        "PYTHONUNBUFFERED": "1",
    })
    dist = job.get("distribution") or {}
    nodes = int(job.get("nodes") or 1)
    if dist.get("kind") == "torchrun" or nodes > 1:
        per = int(dist.get("processes_per_node") or max(1, int((job.get("resources") or {}).get("gpu_count") or 1)))
        env.update({
            "MASTER_ADDR": str(dist.get("master_addr") or "127.0.0.1"),
            "MASTER_PORT": str(dist.get("master_port") or 29500),
            "NNODES": str(nodes),
            "NODE_RANK": str(job.get("node_rank") or 0),
            "WORLD_SIZE": str(nodes * per),
        })
    return env


def build_command(job: dict[str, Any], prepared: dict[str, Any], workdir: Path, env: dict[str, str]) -> list[str]:
    """argv for the job: the user's command, under torchrun / docker when asked."""
    argv = shlex.split(str(job.get("command") or ""))
    if not argv:
        raise RuntimeError("the job has no command")
    py = prepared.get("python")
    dist = job.get("distribution") or {}
    if dist.get("kind") == "torchrun":
        per = int(dist.get("processes_per_node") or max(1, int((job.get("resources") or {}).get("gpu_count") or 1)))
        if argv[0] in ("python", "python3") or argv[0].endswith(("/python", "/python3")):
            argv = argv[1:]
        if argv and argv[0] == "-m":
            argv = argv[1:]
            module = True
        else:
            module = False
        launcher = [py or "python", "-m", "torch.distributed.run",
                    f"--nnodes={env['NNODES']}", f"--nproc_per_node={per}",
                    f"--node_rank={env['NODE_RANK']}", f"--master_addr={env['MASTER_ADDR']}",
                    f"--master_port={env['MASTER_PORT']}"]
        argv = launcher + (["-m"] if module else []) + argv
    elif py and argv[0] in ("python", "python3"):
        argv = [py, *argv[1:]]
    image = prepared.get("image")
    if image:
        gpus = int((job.get("resources") or {}).get("gpu_count") or 0)
        docker = ["docker", "run", "--rm", "--network", "host" if int(job.get("nodes") or 1) > 1 else "bridge",
                  "-v", f"{workdir}:/work", "-w", "/work/code"]
        if gpus:
            docker += ["--gpus", "all"]
        for k, v in env.items():
            if k.startswith(("MLFLOW_", "HP_", "MASTER_", "WORLD_", "NODE_", "NNODES", "PYTHON")) or k in (job.get("env") or {}):
                v = v.replace(str(workdir), "/work")
                docker += ["-e", f"{k}={v}"]
        argv = [*docker, image, *argv]
    return argv


# ------------------------------------------------------------------ streaming


class LogShipper(threading.Thread):
    """Sends output lines in batches; never blocks the job on the network."""

    def __init__(self, client: Any, job_id: str) -> None:
        super().__init__(daemon=True, name="agent-logs")
        self.client, self.job_id = client, job_id
        self.q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=50_000)
        self._halt = threading.Event()

    def put(self, text: str, stream: str = "stdout") -> None:
        try:
            self.q.put_nowait({"stream": stream, "text": text[:8000], "ts": time.time()})
        except queue.Full:
            pass

    def run(self) -> None:
        while not self._halt.is_set():
            self._halt.wait(2.0)
            self.flush()

    def flush(self) -> None:
        batch: list[dict[str, Any]] = []
        while len(batch) < _LOG_BATCH * 5:
            try:
                batch.append(self.q.get_nowait())
            except queue.Empty:
                break
        for i in range(0, len(batch), _LOG_BATCH):
            try:
                self.client.call("POST", f"{WORK}/{self.job_id}/logs", json={"lines": batch[i:i + _LOG_BATCH]})
            except Exception:  # noqa: BLE001 - lost lines are not worth failing the job
                _log.warning("could not send log lines", exc_info=True)

    def stop(self) -> None:
        self._halt.set()
        self.flush()
        self.flush()


class WorkBeat(threading.Thread):
    """Heartbeat for new-kind jobs; sets ``cancelled`` when the server says stop."""

    def __init__(self, client: Any, job_id: str, interval: float) -> None:
        super().__init__(daemon=True, name="agent-work-heartbeat")
        self.client, self.job_id, self.interval = client, job_id, interval
        self.cancelled = threading.Event()
        self.token_rejected = False
        self.ready = False
        #: Image the job runs in; sent with every heartbeat (the server ignores repeats).
        self.image: dict[str, Any] | None = None
        #: ``registry_deleted`` / ``registry_delete_failed`` of the retention pass, sent until the job ends.
        self.registry_report: dict[str, Any] = {}
        self._halt = threading.Event()

    def beat(self) -> None:
        from pycaret_server.agents.client import TokenRejected

        try:
            body: dict[str, Any] = {"ready": self.ready or None}
            if self.image:
                body["image"] = self.image
            body.update(self.registry_report)
            r = self.client.call("POST", f"{WORK}/{self.job_id}/heartbeat", json=body)
            if r.status_code == 200 and r.json().get("cancel"):
                self.cancelled.set()
            elif r.status_code in (404, 409):
                self.cancelled.set()
        except TokenRejected:
            self.token_rejected = True
            self.cancelled.set()
        except Exception:  # noqa: BLE001
            _log.warning("heartbeat failed", exc_info=True)

    def run(self) -> None:
        while not self._halt.wait(self.interval):
            self.beat()
            if self.token_rejected:
                return

    def stop(self) -> None:
        self._halt.set()


class CheckpointSync(threading.Thread):
    """Uploads ``MLFLOW_CHECKPOINT_DIR`` as one tar.gz when it changed (every ``interval`` s).

    Never blocks or fails the job: a failed upload is logged and retried at the next tick.
    """

    def __init__(self, client: Any, job_id: str, folder: Path, scratch: Path, interval: float,
                 max_bytes: int, log: Any) -> None:
        super().__init__(daemon=True, name="agent-checkpoint")
        self.client, self.job_id, self.folder, self.scratch = client, job_id, folder, scratch
        self.interval, self.max_bytes, self.log = max(5.0, float(interval)), int(max_bytes), log
        self._halt = threading.Event()
        self._last: tuple | None = self.signature()
        self._lock = threading.Lock()
        self.uploads = 0

    def signature(self) -> tuple:
        out = []
        for p in sorted(self.folder.rglob("*")):
            if p.is_file() and not p.is_symlink():
                st = p.stat()
                out.append((p.relative_to(self.folder).as_posix(), st.st_size, int(st.st_mtime_ns)))
        return tuple(out)

    def sync(self, *, force: bool = False) -> bool:
        with self._lock:
            sig = self.signature()
            if not sig or (sig == self._last and not force):
                return False
            tar_path = self.scratch / "checkpoint.tar.gz"
            try:
                size = tar_folder(self.folder, tar_path)
                if size > self.max_bytes:
                    self.log(f"[agent] checkpoint of {size} bytes is over the {self.max_bytes} limit: not saved",
                             "stderr")
                    return False
                upload_file(self.client, f"{WORK}/{self.job_id}/checkpoint", tar_path)
                self._last = sig
                self.uploads += 1
                self.log(f"[agent] checkpoint saved ({size} bytes)")
                return True
            except Exception as exc:  # noqa: BLE001
                self.log(f"[agent] checkpoint upload failed: {exc}", "stderr")
                return False
            finally:
                tar_path.unlink(missing_ok=True)

    def run(self) -> None:
        while not self._halt.wait(self.interval):
            self.sync()

    def stop(self) -> None:
        self._halt.set()


def prepare_checkpoint(client: Any, job: dict[str, Any], workdir: Path, env: dict[str, str], log: Any) -> Path | None:
    """The checkpoint folder and the ``MLFLOW_CHECKPOINT_*`` / ``MLFLOW_RESUME*`` variables."""
    ck = job.get("checkpoint")
    if not isinstance(ck, dict):
        return None
    folder = workdir / "checkpoint"
    folder.mkdir(parents=True, exist_ok=True)
    env["MLFLOW_CHECKPOINT_DIR"] = str(folder)
    env["MLFLOW_ATTEMPT"] = str(int(ck.get("attempt") or job.get("attempt") or 1))
    if ck.get("preempted"):
        env["MLFLOW_PREEMPTED"] = "1"
    if ck.get("resume"):
        try:
            arch = download(client, f"{WORK}/{job['job_id']}/checkpoint", workdir / "checkpoint.download")
            extract_archive(arch, folder, max_bytes=max(int(ck.get("max_bytes") or 0) * 4, 1 << 20))
            arch.unlink(missing_ok=True)
            env["MLFLOW_RESUME"] = "1"
            env["MLFLOW_RESUME_FROM"] = str(folder)
            log("[agent] resuming from the last checkpoint")
        except Exception as exc:  # noqa: BLE001 - start from scratch rather than not at all
            log(f"[agent] no checkpoint to resume from ({exc}); starting from scratch", "stderr")
    return folder


def _terminate(p: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            p.terminate()
        else:
            os.killpg(p.pid, signal.SIGTERM)
        p.wait(timeout=20)
    except Exception:  # noqa: BLE001
        try:
            if os.name == "nt":
                p.kill()
            else:
                os.killpg(p.pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------- the job


def _fetch_code(client: Any, job: dict[str, Any], workdir: Path, log: Any) -> Path:
    src = job.get("source") or {}
    code = workdir / "code"
    if src.get("kind") == "git":
        url = str(src.get("url") or "")
        if not url.startswith(("https://", "http://")):
            raise RuntimeError("only https git URLs are supported")
        env = {k: os.environ[k] for k in ("PATH", "HOME", "SYSTEMROOT") if k in os.environ}
        env["GIT_TERMINAL_PROMPT"] = "0"
        if src.get("token"):
            helper = workdir / ("askpass.bat" if os.name == "nt" else "askpass.sh")
            if os.name == "nt":
                helper.write_text("@echo off\r\necho %MLFLOW_GIT_TOKEN%\r\n", encoding="utf-8")
            else:
                helper.write_text('#!/bin/sh\nprintf "%s" "$MLFLOW_GIT_TOKEN"\n', encoding="utf-8")
                helper.chmod(0o700)
            env["GIT_ASKPASS"] = str(helper)
            env["MLFLOW_GIT_TOKEN"] = str(src["token"])
        ref = src.get("ref")
        log(f"[agent] git clone {url}" + (f" @ {ref}" if ref else ""))
        _run_git(["git", "clone", "--quiet", "--no-tags", url, str(code)], env)
        if ref:
            _run_git(["git", "-C", str(code), "checkout", "--quiet", str(ref)], env)
    else:
        log("[agent] downloading the uploaded code")
        arch = download(client, src["url"], workdir / "code.archive")
        extract_archive(arch, code)
        arch.unlink(missing_ok=True)
    sub = str(src.get("subdir") or "")
    if sub:
        rel = _safe(sub)
        if rel is None or not (code / rel).is_dir():
            raise RuntimeError(f"the folder {sub!r} does not exist in the code")
        return code / rel
    return code


def _run_git(cmd: list[str], env: dict[str, str]) -> None:
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=900)
    if p.returncode != 0:
        tail = (p.stderr or "").strip().splitlines()[-1:] or [""]
        raise RuntimeError(f"git failed: {tail[0][:300]}")


def run_training(client: Any, job: dict[str, Any], base_url: str, *, stop: threading.Event | None = None) -> str:
    """Run one node of a training job; returns ``succeeded`` | ``failed`` | ``cancelled``."""
    from pycaret_server.agents.client import TokenRejected

    job_id = job["job_id"]
    shipper = LogShipper(client, job_id)
    beat = WorkBeat(client, job_id, float(job.get("heartbeat_interval_seconds") or 15))
    shipper.start()
    beat.start()
    workdir = Path(tempfile.mkdtemp(prefix="mlflow-job-"))
    dirs = {"inputs": workdir / "inputs", "output": workdir / "output"}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    body: dict[str, Any] = {"status": "failed"}
    ck_sync: CheckpointSync | None = None
    ck_folder: Path | None = None
    try:
        try:
            cwd = _fetch_code(client, job, workdir, shipper.put)
            for item in job.get("inputs") or []:
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", str(item["name"]))[:64]
                shipper.put(f"[agent] input {name}")
                download(client, item["url"], dirs["inputs"] / f"{name}.{item.get('format') or 'csv'}")
            prepared = prepare_environment(job.get("environment"), shipper.put)
            beat.registry_report = {k: v for k, v in (prepared.get("registry_report") or {}).items() if v}
            image_info = prepared.get("image_info")
            if image_info:
                beat.image = image_info
                shipper.put(
                    f"[agent] image {image_info.get('ref')} {image_info.get('digest')} ({image_info.get('source')})"
                )
            env = job_environment(job, base_url, dirs)
            if prepared.get("path_prefix"):
                env["PATH"] = prepared["path_prefix"] + os.pathsep + env.get("PATH", "")
            ck_folder = prepare_checkpoint(client, job, workdir, env, shipper.put)
            argv = build_command(job, prepared, workdir, env)
        except TokenRejected:
            raise
        except Exception as exc:  # noqa: BLE001
            shipper.put(f"[agent] could not start: {exc}", "stderr")
            body = {"status": "failed", "error": str(exc)[:2000]}
            return _finish(client, job_id, body, beat, shipper)
        if beat.cancelled.is_set():
            return _stopped(beat)
        shipper.put(f"[agent] running: {' '.join(shlex.quote(a) for a in argv[:40])}")
        kw: dict[str, Any] = {}
        if os.name != "nt":
            kw["start_new_session"] = True
        p = subprocess.Popen(argv, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, errors="replace", bufsize=1, **kw)

        def pump(stream: Any, name: str) -> None:
            for line in stream:
                shipper.put(line.rstrip("\n"), name)

        readers = [threading.Thread(target=pump, args=(p.stdout, "stdout"), daemon=True),
                   threading.Thread(target=pump, args=(p.stderr, "stderr"), daemon=True)]
        for t in readers:
            t.start()
        ck = job.get("checkpoint") or {}
        if ck_folder is not None and ck.get("upload"):
            ck_sync = CheckpointSync(client, job_id, ck_folder, workdir, float(ck.get("interval_seconds") or 300),
                                     int(ck.get("max_bytes") or 0), shipper.put)
            ck_sync.start()
        deadline = time.monotonic() + int(job.get("timeout_seconds") or 86400)
        while p.poll() is None:
            if beat.cancelled.is_set() or (stop is not None and stop.is_set()):
                shipper.put("[agent] stopping the process", "stderr")
                _terminate(p)
                break
            if time.monotonic() > deadline:
                shipper.put("[agent] time limit reached: stopping the process", "stderr")
                _terminate(p)
                break
            time.sleep(0.5)
        for t in readers:
            t.join(timeout=10)
        if ck_sync is not None:
            ck_sync.stop()
            ck_sync.sync()  # what the code saved last (on SIGTERM too)
        if beat.cancelled.is_set():
            return _stopped(beat)
        if stop is not None and stop.is_set() and pool_node():
            # The pod is being taken away (spot reclaim, eviction): resumable on another node.
            shipper.put("[agent] this node is being preempted; the job resumes elsewhere", "stderr")
            return _finish(client, job_id, {"status": "failed", "reason": "preempted",
                                            "exit_code": int(p.returncode or 0)}, beat, shipper)
        code = p.returncode
        if code != 0:
            shipper.put(f"[agent] the command exited with code {code}", "stderr")
            return _finish(client, job_id, {"status": "failed", "exit_code": int(code or 0)}, beat, shipper)
        up = (job.get("uploads") or {}).get("package")
        if up and (dirs["output"] / MANIFEST).is_file():
            shipper.put("[agent] uploading the model package")
            tar_path = workdir / "package.tar.gz"
            size = tar_folder(dirs["output"], tar_path)
            if size > int(up.get("max_bytes") or 0):
                return _finish(client, job_id, {"status": "failed", "exit_code": 0,
                                                "error": "the model package is larger than allowed"}, beat, shipper)
            try:
                upload_file(client, up["url"], tar_path)
            except Exception as exc:  # noqa: BLE001
                shipper.put(f"[agent] package upload failed: {exc}", "stderr")
                return _finish(client, job_id, {"status": "failed", "exit_code": 0, "error": str(exc)[:500]},
                               beat, shipper)
        elif up:
            shipper.put(f"[agent] no {MANIFEST} in the output folder: no model package to register")
        return _finish(client, job_id, {"status": "succeeded", "exit_code": 0}, beat, shipper)
    finally:
        beat.stop()
        shipper.stop()
        shutil.rmtree(workdir, ignore_errors=True)


def pool_node() -> bool:
    """This agent is a node the platform launched on a compute pool (Kubernetes)."""
    return os.environ.get("MLFLOW_AGENT_POOL_NODE", "").strip() == "1"


def _stopped(beat: WorkBeat) -> str:
    from pycaret_server.agents.client import TokenRejected

    if beat.token_rejected:
        raise TokenRejected()
    return "cancelled"


def _finish(client: Any, job_id: str, body: dict[str, Any], beat: WorkBeat, shipper: LogShipper) -> str:
    if beat.image and "image" not in body:
        body = {**body, "image": beat.image}
    if beat.registry_report:
        body = {**beat.registry_report, **body}
    shipper.flush()
    beat.beat()
    if beat.cancelled.is_set():
        return _stopped(beat)
    r = client.call("POST", f"{WORK}/{job_id}/finish", json=body)
    if r.status_code == 409:
        return "cancelled"
    if r.status_code >= 400:
        raise RuntimeError(f"send the result: HTTP {r.status_code}")
    return str(body["status"])


__all__ = ["extract_archive", "run_training", "tar_folder"]
