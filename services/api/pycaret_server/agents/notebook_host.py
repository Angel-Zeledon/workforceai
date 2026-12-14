"""Agent side of notebooks: run the workspace's Jupyter servers and notebook jobs on THIS machine.

Started by ``pycaret-server agent`` when ``MLFLOW_AGENT_NOTEBOOKS=1`` (needs docker). Outbound HTTPS/WSS only:

* claims commands (``start_server`` / ``stop_server`` / ``refresh_credentials`` / ``run_notebook``),
* starts the container with the hardened argv of ``notebooks.runtime`` (one named volume per user, port on
  127.0.0.1 only), writes the kernel's API key into the user's ``~/.config/mymlflow/credentials.json``,
* keeps one outbound WebSocket tunnel per server so the API can proxy the browser without opening a port,
* reports activity so idle servers are shut down,
* runs notebook jobs with papermill in a throw-away container.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pycaret_server.notebooks import runtime as rt

_log = logging.getLogger("pycaret.agent.notebooks")

API = "/api/v1/agent/notebooks"
CREDENTIALS_PATH = f"{rt.HOME}/.config/mymlflow/credentials.json"
#: Secrets that go to the user's credentials file, not into the container's environment.
FILE_SECRETS = ("MLFLOW_ES_API_KEY",)


def credentials_json(api_key: str, url: str | None, workspace_id: str | None) -> str:
    return json.dumps({"api_key": api_key, "url": url, "workspace_id": workspace_id})


class NotebookHost:
    """Executes notebook commands. ``client`` is the agent's ``AgentClient``; ``launcher`` runs docker."""

    def __init__(
        self,
        client: Any,
        *,
        api_url: str,
        launcher: rt.DockerLauncher | None = None,
        tunnel_factory: Callable[..., Any] | None = None,
        wait_ready: Callable[[str, str], bool] | None = None,
        job_runner: rt.Runner | None = None,
        job_image: str | None = None,
        network: str | None = None,
    ) -> None:
        self.client = client
        self.api_url = api_url.rstrip("/")
        self.launcher = launcher or rt.DockerLauncher()
        self.tunnel_factory = tunnel_factory or TunnelClient
        self.wait_ready = wait_ready or _wait_ready
        self.job_runner = job_runner or rt._default_runner
        self.job_image = job_image
        self.network = network
        self.tunnels: dict[str, Any] = {}
        self.upstreams: dict[str, str] = {}
        self.tokens: dict[str, str] = {}

    # ------------------------------------------------------------ loop

    def poll_once(self) -> bool:
        """Claim one command and run it; ``True`` when there was one."""
        r = self.client.call("POST", f"{API}/commands/claim")
        if r.status_code >= 400:
            raise RuntimeError(f"claim: HTTP {r.status_code}")
        cmd = (r.json() or {}).get("command")
        if not cmd:
            return False
        try:
            ok, result, error, extra = self.handle(cmd)
        except Exception as exc:  # noqa: BLE001 - reported, never crashes the agent
            ok, result, error, extra = False, None, f"{type(exc).__name__}: {exc}"[:500], {}
        body = {"ok": ok, "result": result, "error": error, **extra}
        self.client.call("POST", f"{API}/commands/{cmd['id']}/finish", json=body)
        return True

    def handle(self, cmd: dict[str, Any]) -> tuple[bool, dict[str, Any] | None, str | None, dict[str, Any]]:
        kind = cmd.get("kind")
        payload = cmd.get("payload") or {}
        if kind == "start_server":
            return True, self.start_server(cmd, payload), None, {}
        if kind == "stop_server":
            self.stop_server(payload)
            return True, None, None, {}
        if kind == "refresh_credentials":
            self.refresh(payload)
            return True, None, None, {}
        if kind == "run_notebook":
            return self.run_notebook(cmd, payload)
        return False, None, f"unknown command {kind!r}", {}

    # ------------------------------------------------------------ servers

    def start_server(self, cmd: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
        env = dict(p.get("env") or {})
        file_secrets = {k: env.pop(k) for k in FILE_SECRETS if k in env}
        url = env.get("MLFLOW_ES_URL") or self.api_url
        env["MLFLOW_ES_URL"] = url
        spec = rt.ServerSpec(
            server_id=p["server_id"], image=p["image"], flavor=p.get("flavor", "jupyterlab"), cpu=float(p["cpu"]),
            memory_mb=int(p["memory_mb"]), gpu=int(p.get("gpu", 0)), home_volume=p["home_volume"], env=env,
            network=self.network, ssh=bool(p.get("ssh")),
        )
        info = self.launcher.start(spec)
        upstream = info["upstream"]
        ssh_upstream = info.get("ssh_upstream")
        try:
            token = env.get("JUPYTER_TOKEN", "")
            deadline = time.monotonic() + 300
            while not self.wait_ready(upstream, token):
                if time.monotonic() > deadline:
                    raise RuntimeError("the notebook server did not become ready in time")
                time.sleep(1.0)
            key = file_secrets.get("MLFLOW_ES_API_KEY")
            if key:
                self.launcher.write_file(
                    info["handle"], CREDENTIALS_PATH, credentials_json(key, url, env.get("MLFLOW_ES_WORKSPACE_ID"))
                )
            self.upstreams[spec.server_id] = upstream
            self.tokens[spec.server_id] = token
            tunnel = self.tunnel_factory(
                url=self.api_url, path=cmd.get("tunnel_path") or f"{API}/servers/{spec.server_id}/tunnel",
                client=self.client, upstream=upstream, server_id=spec.server_id, ssh_upstream=ssh_upstream,
            )
            self.tunnels[spec.server_id] = tunnel
            tunnel.start()
        except Exception:
            try:
                self.launcher.stop(info["handle"])
            finally:
                self.upstreams.pop(spec.server_id, None)
            raise
        return {"handle": info["handle"]}

    def stop_server(self, p: dict[str, Any]) -> None:
        sid = p.get("server_id")
        tunnel = self.tunnels.pop(sid, None)
        if tunnel is not None:
            tunnel.stop()
        self.upstreams.pop(sid, None)
        self.tokens.pop(sid, None)
        handle = p.get("handle")
        if handle:
            self.launcher.stop(handle)

    def refresh(self, p: dict[str, Any]) -> None:
        key = (p.get("env") or {}).get("MLFLOW_ES_API_KEY")
        handle = p.get("handle")
        if key and handle:
            self.launcher.write_file(handle, CREDENTIALS_PATH, credentials_json(key, self.api_url, None))

    def loop(self, stop: threading.Event, report_every: float = 60.0) -> None:
        """Claim commands until ``stop``; every ``report_every`` s tell the API how busy each server is."""
        last = 0.0
        backoff = 1.0
        while not stop.is_set():
            try:
                self.poll_once()
                backoff = 1.0
                if time.monotonic() - last >= report_every:
                    last = time.monotonic()
                    for sid, tok in list(self.tokens.items()):
                        self.report_activity(sid, tok)
            except Exception as exc:  # noqa: BLE001
                _log.warning("notebook loop: %s; retrying in %.0fs", exc, backoff)
                stop.wait(backoff)
                backoff = min(30.0, backoff * 2)

    def report_activity(self, server_id: str, token: str) -> None:
        """Tell the API what Jupyter says about activity (busy kernels / last activity)."""
        upstream = self.upstreams.get(server_id)
        if not upstream:
            return
        state = _jupyter_status(upstream, token)
        if state is None:
            return
        self.client.call("POST", f"{API}/servers/{server_id}/status", json=state)

    # ------------------------------------------------------------ jobs

    def run_notebook(self, cmd: dict[str, Any], p: dict[str, Any]) -> tuple[bool, dict | None, str | None, dict]:
        started = time.monotonic()
        r = self.client.call("GET", cmd["input_url"])
        if r.status_code >= 400:
            return False, None, f"could not download the notebook (HTTP {r.status_code})", {}
        env = dict(p.get("env") or {})
        env.setdefault("MLFLOW_ES_URL", self.api_url)
        image = self.job_image or os.environ.get("MLFLOW_AGENT_NOTEBOOK_IMAGE") or "mymlflow/notebook-server:latest"
        with tempfile.TemporaryDirectory(prefix="mlfes-nbjob-") as tmp:
            Path(tmp, "in.ipynb").write_text(json.dumps(r.json()), encoding="utf-8")
            os.chmod(tmp, 0o777)  # the container's user (1000) writes the output here
            argv = ["docker", *rt.build_job_args(
                image=image, workdir=tmp, cpu=2, memory_mb=4096, env_names=list(env), kernel=p.get("kernel", "python3"),
                timeout_seconds=int(p.get("timeout_seconds", 3600)), name=f"mlfes-nbjob-{p['run_id'][:20]}",
                network=self.network,
            )]
            try:
                res = self.job_runner(argv, env, None, int(p.get("timeout_seconds", 3600)) + 120)
                rc, err = res.returncode, (res.stderr or "")[-1500:]
            except Exception as exc:  # noqa: BLE001 - includes subprocess timeout
                rc, err = 124, f"{type(exc).__name__}: {exc}"
            out = Path(tmp, "out.ipynb")
            error_cells = 0
            if out.is_file() and out.stat().st_size <= int(p.get("max_output_bytes", 50 * 1024 * 1024)):
                data = out.read_bytes()
                try:
                    error_cells = sum(
                        1 for c in json.loads(data).get("cells", [])
                        if any(o.get("output_type") == "error" for o in c.get("outputs", []) or [])
                    )
                except ValueError:
                    pass
                up = self.client.call(
                    "PUT", cmd["output_url"], content=data, headers={"Content-Type": "application/json"}
                )
                if up.status_code >= 400:
                    return False, None, f"could not upload the executed notebook (HTTP {up.status_code})", {}
        ok = rc == 0
        extra = {"error_cells": error_cells, "duration_ms": (time.monotonic() - started) * 1000.0}
        return ok, None, None if ok else (err.strip() or f"papermill exited with {rc}")[:1800], extra


# ---------------------------------------------------------------------- helpers


def _wait_ready(upstream: str, token: str) -> bool:
    import httpx

    try:
        r = httpx.get(f"http://{upstream}/api/status", headers={"Authorization": f"token {token}"}, timeout=3.0)
        return r.status_code < 500 and r.status_code != 404 or r.status_code in (200, 403)
    except httpx.HTTPError:
        return False


def _jupyter_status(upstream: str, token: str) -> dict[str, Any] | None:
    import httpx

    try:
        r = httpx.get(f"http://{upstream}/api/status", headers={"Authorization": f"token {token}"}, timeout=5.0)
        if r.status_code != 200:
            return None
        d = r.json()
        return {
            "state": "running", "busy_kernels": int(d.get("connections", 0) and d.get("kernels", 0) or 0),
            "last_activity": d.get("last_activity"),
        }
    except (httpx.HTTPError, ValueError):
        return None


#: Simultaneous SSH sessions one server accepts through the tunnel.
MAX_SSH_STREAMS = 4


def _close_socket(sock: Any) -> None:
    try:
        sock.shutdown(2)
    except Exception:  # noqa: BLE001
        pass
    try:
        sock.close()
    except Exception:  # noqa: BLE001
        pass


class TunnelClient(threading.Thread):
    """One outbound WebSocket to the API; relays frames to the container on ``upstream``."""

    def __init__(
        self, *, url: str, path: str, client: Any, upstream: str, server_id: str, connect: Any = None,
        ssh_upstream: str | None = None,
    ) -> None:
        super().__init__(name=f"nb-tunnel-{server_id[:8]}", daemon=True)
        self.url, self.path, self.client = url, path, client
        self.upstream, self.server_id = upstream, server_id
        #: ``host:port`` of the container's published sshd (only when SSH was asked for).
        self.ssh_upstream = ssh_upstream
        self._upstream_tcp: dict[str, Any] = {}
        self._connect = connect
        self._stop = threading.Event()
        self._send_lock = threading.Lock()
        self._ws: Any = None
        self._upstream_ws: dict[str, Any] = {}

    def stop(self) -> None:
        self._stop.set()
        for sock in list(self._upstream_tcp.values()):
            _close_socket(sock)
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:  # noqa: BLE001
                pass

    def run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self._session()
                backoff = 1.0
            except Exception as exc:  # noqa: BLE001
                _log.warning("tunnel %s: %s; retrying in %.0fs", self.server_id[:8], exc, backoff)
            if self._stop.wait(backoff):
                return
            backoff = min(30.0, backoff * 2)

    def _session(self) -> None:
        if self._connect is None:
            from websockets.sync.client import connect as _connect

            self._connect = _connect
        parts = urlsplit(self.url)
        scheme = "wss" if parts.scheme == "https" else "ws"
        target = f"{scheme}://{parts.netloc}{self.path}"
        with self._connect(target, additional_headers=self.client.headers, max_size=64 * 1024 * 1024) as ws:
            self._ws = ws
            for raw in ws:
                if self._stop.is_set():
                    return
                try:
                    frame = json.loads(raw)
                except ValueError:
                    continue
                threading.Thread(target=self.on_frame, args=(frame,), daemon=True).start()

    def send(self, frame: dict[str, Any]) -> None:
        with self._send_lock:
            if self._ws is not None:
                self._ws.send(json.dumps(frame, separators=(",", ":")))

    def on_frame(self, f: dict[str, Any]) -> None:
        kind, sid = f.get("t"), f.get("id")
        try:
            if kind == "req":
                self._http(f)
            elif kind == "ws_open":
                self._ws_open(f)
            elif kind == "ws_msg":
                tcp = self._upstream_tcp.get(sid)
                if tcp is not None:
                    if f.get("data"):
                        tcp.sendall(base64.b64decode(f["data"]))
                    return
                up = self._upstream_ws.get(sid)
                if up is not None:
                    up.send(f["text"] if f.get("text") is not None else base64.b64decode(f.get("data") or ""))
            elif kind == "ws_close":
                tcp = self._upstream_tcp.pop(sid, None)
                if tcp is not None:
                    _close_socket(tcp)
                up = self._upstream_ws.pop(sid, None)
                if up is not None:
                    up.close()
        except Exception as exc:  # noqa: BLE001
            self.send({"t": "err", "id": sid, "message": f"{type(exc).__name__}"[:100]})

    def _http(self, f: dict[str, Any]) -> None:
        import httpx

        sid = f["id"]
        url = f"http://{self.upstream}{f['path']}" + (f"?{f['query']}" if f.get("query") else "")
        body = base64.b64decode(f["body"]) if f.get("body") else None
        with httpx.stream(
            f["method"], url, headers=[(k, v) for k, v in f.get("headers", [])], content=body,
            timeout=httpx.Timeout(60.0, connect=5.0), follow_redirects=False,
        ) as r:
            self.send({"t": "res", "id": sid, "status": r.status_code, "headers": list(r.headers.items())})
            for chunk in r.iter_raw(65536):
                self.send({"t": "chunk", "id": sid, "data": base64.b64encode(chunk).decode("ascii")})
        self.send({"t": "end", "id": sid})

    def _ssh_open(self, f: dict[str, Any]) -> None:
        """Bridge a stream to the container's sshd as raw TCP (the API sends bytes as ``ws_msg`` frames)."""
        import socket

        sid = f["id"]
        if not self.ssh_upstream:
            raise RuntimeError("ssh is not enabled on this server")
        if len(self._upstream_tcp) >= MAX_SSH_STREAMS:
            raise RuntimeError("too many ssh sessions")
        host, _, port = self.ssh_upstream.rpartition(":")
        sock = socket.create_connection((host, int(port)), timeout=5.0)
        sock.settimeout(None)
        self._upstream_tcp[sid] = sock
        self.send({"t": "ws_ok", "id": sid, "subprotocol": None})

        def pump() -> None:
            try:
                while True:
                    data = sock.recv(32 * 1024)
                    if not data:
                        break
                    self.send({"t": "ws_msg", "id": sid, "data": base64.b64encode(data).decode("ascii")})
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._upstream_tcp.pop(sid, None)
                _close_socket(sock)
                try:
                    self.send({"t": "ws_close", "id": sid, "code": 1000})
                except Exception:  # noqa: BLE001
                    pass

        threading.Thread(target=pump, daemon=True).start()

    def _ws_open(self, f: dict[str, Any]) -> None:
        from websockets.sync.client import connect

        sid = f["id"]
        target = f.get("target")
        if target is not None:
            if target != "ssh":  # only the ssh bridge exists; anything else is refused
                raise RuntimeError("unknown target")
            self._ssh_open(f)
            return
        url = f"ws://{self.upstream}{f['path']}" + (f"?{f['query']}" if f.get("query") else "")
        up = connect(
            url, additional_headers=[(k, v) for k, v in f.get("headers", [])
                                     if k.lower() in ("authorization", "cookie", "origin")],
            subprotocols=f.get("subprotocols") or None, max_size=64 * 1024 * 1024,
        )
        self._upstream_ws[sid] = up
        self.send({"t": "ws_ok", "id": sid, "subprotocol": getattr(up, "subprotocol", None)})

        def pump() -> None:
            try:
                for msg in up:
                    if isinstance(msg, bytes):
                        self.send({"t": "ws_msg", "id": sid, "data": base64.b64encode(msg).decode("ascii")})
                    else:
                        self.send({"t": "ws_msg", "id": sid, "text": msg})
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._upstream_ws.pop(sid, None)
                try:
                    self.send({"t": "ws_close", "id": sid, "code": 1000})
                except Exception:  # noqa: BLE001
                    pass

        threading.Thread(target=pump, daemon=True).start()
