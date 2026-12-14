"""Code-first commands of ``mymlflow``: run, submit, logs, jobs, runs, artifacts, models, envs, init, ssh, code.

Registered by :func:`mlflow_es.cli.build_parser`; each ``cmd_*`` returns the exit code.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlsplit

import httpx

from mlflow_es import _pack, _wsclient, devx
from mlflow_es.cli import CliError, _client, _kv, _url, _workspace
from mlflow_es.project import STARTER, ProjectError, find_project_file, load_project

EXIT_FAILED = 1
EXIT_CANCELLED = 2
EXIT_INTERRUPTED = 130


def _opts(args: argparse.Namespace) -> devx.RunOptions:
    extra: dict[str, str] = {}
    for item in getattr(args, "env_var", None) or []:
        if "=" not in item:
            raise CliError(f"--env-var {item!r} must look like NAME=value")
        k, _, v = item.partition("=")
        extra[k] = v
    return devx.RunOptions(
        workspace=getattr(args, "workspace", None) or os.environ.get("MLFLOW_ES_WORKSPACE_ID"),
        project=args.project, entry_point=args.entry_point, params=_kv(args.param or []), env=args.env,
        git_ref=args.git_ref, repository_id=args.repository, ref=args.ref, subdir=args.subdir, gpus=args.gpus,
        cpus=args.cpus, memory_gb=args.memory, agents=list(args.agent or []), nodes=args.nodes, name=args.name,
        timeout_minutes=args.timeout, register=args.register, exclude=list(args.exclude or []),
        extra_env=extra, retries=args.retries, include_secrets_files=args.include_secrets_files,
    )


def _table(rows: Sequence[Sequence[Any]], out: TextIO) -> None:
    for r in rows:
        print("  ".join("" if c is None else str(c) for c in r).rstrip(), file=out)


# ---------------------------------------------------------------- run / submit


def cmd_run(
    args: argparse.Namespace, out: TextIO, err: TextIO, http: httpx.Client | None, *, follow: bool
) -> int:
    proj = load_project(args.path, file=args.file)
    if args.git_ref and args.repository:
        raise CliError("use --git-ref or --repository, not both")
    pl = devx.plan(proj, _opts(args))
    if args.dry_run:
        for line in devx.describe(pl):
            print(line, file=out)
        return 0
    with _client(args, http) as c:
        ws = devx.workspace_id(c, pl.options, proj)
        job = devx.submit(c, pl, say=lambda m: print(m, file=err))
        print(f"submitted job {job.id} ({job.status})", file=out)
        base = _url(args)
        if follow and not args.detach:
            try:
                job = devx.follow(c, job, out, err)
            except KeyboardInterrupt:
                if args.cancel_on_interrupt:
                    c.training_jobs.cancel(job.id)
                    print(f"\ncancelled job {job.id}", file=err)
                    return EXIT_INTERRUPTED
                print(f"\nstopped watching; the job keeps running. Resume with: mymlflow logs {job.id} --follow",
                      file=err)
                return EXIT_INTERRUPTED
        elif args.wait:
            job = c.training_jobs.wait(job.id, raise_on_failure=False, timeout=args.wait_timeout)
        else:
            print(f"follow it with: mymlflow logs {job.id} --follow", file=out)
            return 0
        for line in devx.summary(job, base, ws):
            print(line, file=out)
        return 0 if job.succeeded else (EXIT_CANCELLED if job.status == "cancelled" else EXIT_FAILED)


def cmd_logs(args: argparse.Namespace, out: TextIO, err: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        job = c.training_jobs.get(args.job_id)
        multi = (job.distribution or {}).get("nodes", 1) > 1
        if args.follow:
            try:
                for line in c.training_jobs.follow_logs(job.id, poll_interval=args.poll):
                    if args.node is None or line.get("node") == args.node:
                        devx.print_log_line(line, out, err, multi_node=bool(multi))
            except KeyboardInterrupt:
                return EXIT_INTERRUPTED
            final = c.training_jobs.get(job.id)
            return 0 if final.succeeded or not final.is_terminal else EXIT_FAILED
        lines: list[dict[str, Any]] = []
        cursor = 0
        while True:
            page = c.training_jobs.logs(job.id, after=cursor, limit=500)
            got = list(page.get("lines") or [])
            lines += [x for x in got if args.node is None or x.get("node") == args.node]
            nxt = page.get("next")
            if not got or not isinstance(nxt, int) or nxt <= cursor:
                break
            cursor = nxt
            if len(lines) > 200_000:
                break
        for line in lines[-args.tail :] if args.tail else lines:
            devx.print_log_line(line, out, err, multi_node=bool(multi))
    return 0


def cmd_jobs(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        tj = c.training_jobs
        if args.action == "list":
            rows = tj.list(_workspace(args), project_id=args.project, status=args.status, limit=args.limit)
            _table([[j.id, f"{j.status:<9}", j.name, (j.created_at or "")[:19]] for j in rows], out)
        elif args.action == "get":
            for line in devx.summary(tj.get(args.job_id), _url(args), None):
                print(line, file=out)
        elif args.action == "cancel":
            print(f"{args.job_id}  {tj.cancel(args.job_id).status}", file=out)
        else:
            j = tj.retry(args.job_id)
            print(f"{j.id}  {j.status}", file=out)
    return 0


# ----------------------------------------------------------- runs / artifacts


def cmd_runs_list(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    if not (args.project or args.experiment):
        raise CliError("pass --project or --experiment")
    with _client(args, http) as c:
        it = c.tracking.search_runs(
            experiment_ids=[args.experiment] if args.experiment else None,
            project_id=None if args.experiment else args.project,
            filter=args.filter, order_by=args.order_by or None, max_results=args.limit,
        )
        rows = [[r.get("id") or r.get("run_id"), f"{r.get('status', ''):<9}", r.get("name"),
                 str(r.get("started_at") or "")[:19]] for r in it]
        _table(rows, out)
    return 0


def cmd_runs_get(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        r = c.tracking.get_run(args.run_id)
    print(f"{r.get('id')}  {r.get('status')}  {r.get('name')}", file=out)
    for title, key in (("params", "params"), ("metrics", "metrics")):
        data = r.get(key) or {}
        for k in sorted(data):
            v = data[k]
            print(f"  {title[:-1]:<6} {k} = {v.get('value') if isinstance(v, dict) else v}", file=out)
    return 0


def cmd_artifacts(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        if args.action == "list":
            for e in c.tracking.list_artifacts(args.run_id, args.path or None):
                print(f"{'dir ' if e.get('is_dir') else 'file'}  {e.get('size') or '':>10}  {e.get('path') or e.get('name')}",
                      file=out)
        else:
            dest = Path(args.output or ".")
            dest.mkdir(parents=True, exist_ok=True)
            got = c.tracking.download_artifacts(args.run_id, args.path or "", dest)
            print(str(got), file=out)
    return 0


def cmd_models(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        if args.action == "list":
            _table([[m.get("id"), m.get("name"), f"v{m.get('current_version')}" if m.get("current_version") else "-"]
                    for m in c.models.list(_workspace(args))], out)
        elif args.action == "versions":
            mid = _model_id(c, args)
            _table([[f"v{v.get('version')}", v.get("status"), v.get("run_id") or "-", str(v.get("promoted_at") or "")[:19]]
                    for v in c.models.versions(mid)], out)
        else:
            _table([[p.id, p.name, p.status, (p.created_at or "")[:19]] for p in c.model_packages.list(_workspace(args))],
                   out)
    return 0


def _model_id(c: Any, args: argparse.Namespace) -> str:
    models = c.models.list(_workspace(args))
    for m in models:
        if m.get("id") == args.model:
            return m["id"]
    hits = [m for m in models if (m.get("name") or "").lower() == args.model.lower()]
    if len(hits) == 1:
        return hits[0]["id"]
    raise CliError(f"model {args.model!r} not found")


def cmd_envs(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        _table([[e.id, f"{e.name} v{e.version}", e.kind, "gpu" if e.gpu else ""]
                for e in c.training_environments.list(_workspace(args))], out)
    return 0


def cmd_init(args: argparse.Namespace, out: TextIO) -> int:
    root = Path(args.path)
    root.mkdir(parents=True, exist_ok=True)
    target = root / "mymlflow.yaml"
    if find_project_file(root) is not None and not args.force:
        raise CliError(f"{find_project_file(root)} exists; pass --force to overwrite")
    target.write_text(STARTER.format(name=(root.resolve().name or "project")[:100]), encoding="utf-8")
    print(f"Wrote {target}. Edit it, then run: mymlflow run", file=out)
    return 0


# ----------------------------------------------------------------- ssh / code


def _pubkeys(paths: Sequence[str]) -> list[str]:
    cands = [Path(p).expanduser() for p in paths] or [
        Path.home() / ".ssh" / n for n in ("id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub")
    ]
    keys: list[str] = []
    for p in cands:
        if p.is_file():
            line = p.read_text(encoding="utf-8", errors="replace").strip().splitlines()[:1]
            if line and line[0].startswith(("ssh-", "ecdsa-", "sk-")):
                keys.append(line[0])
                if not paths:
                    break
        elif paths:
            raise CliError(f"public key file not found: {p}")
    return keys


def start_with_ssh(args: argparse.Namespace) -> list[str] | None:
    if not getattr(args, "ssh", False) and not getattr(args, "ssh_key", None):
        return None
    keys = _pubkeys(args.ssh_key or [])
    if not keys:
        raise CliError("no SSH public key found; create one with ssh-keygen or pass --ssh-key PATH.pub")
    return keys


def _proxy_command(server_id: str, args: argparse.Namespace) -> str:
    exe = shutil.which("mymlflow")
    base = [exe] if exe else [sys.executable, "-m", "mlflow_es.cli"]
    extra = []
    if getattr(args, "url", None):
        extra += ["--url", args.url]
    return shlex.join([*base, *extra, "ssh-proxy", server_id])


def cmd_ssh_config(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        info = c.notebooks.connect(args.server_id)
    ssh = info.get("ssh") or {}
    if not ssh.get("enabled"):
        raise CliError("this server was started without SSH; start it again with: mymlflow servers start --ssh")
    alias = ssh.get("host_alias") or f"mymlflow-{args.server_id[:8]}"
    ident = f"    IdentityFile {args.identity}\n" if args.identity else ""
    print(
        f"Host {alias}\n    HostName {alias}\n    User {ssh.get('user') or 'jovyan'}\n{ident}"
        f"    ProxyCommand {_proxy_command(args.server_id, args)}\n    StrictHostKeyChecking accept-new\n"
        f"    ServerAliveInterval 30",
        file=out,
    )
    return 0


def cmd_ssh(args: argparse.Namespace, out: TextIO, http: httpx.Client | None,
            runner: Callable[[list[str]], int] | None = None) -> int:
    with _client(args, http) as c:
        info = c.notebooks.connect(args.server_id)
    ssh = info.get("ssh") or {}
    if not ssh.get("enabled"):
        raise CliError("this server was started without SSH; start it again with: mymlflow servers start --ssh")
    if info.get("status") not in (None, "running"):
        raise CliError(f"the server is {info.get('status')}, not running")
    alias = ssh.get("host_alias") or f"mymlflow-{args.server_id[:8]}"
    argv = ["ssh", "-o", f"ProxyCommand={_proxy_command(args.server_id, args)}", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ServerAliveInterval=30"]
    if args.identity:
        argv += ["-i", args.identity]
    argv += [f"{ssh.get('user') or 'jovyan'}@{alias}", *(args.ssh_args or [])]
    if runner is None:
        if shutil.which("ssh") is None:
            raise CliError("the ssh program is not installed on this computer")
        return subprocess.call(argv)  # noqa: S603 - argv list, no shell
    return runner(argv)


def cmd_ssh_proxy(args: argparse.Namespace, http: httpx.Client | None, *, stdin: Any = None, stdout: Any = None,
                  connect: Callable[..., _wsclient.WebSocket] | None = None) -> int:
    """Relay stdin/stdout through the platform WebSocket (used as ssh ``ProxyCommand``)."""
    with _client(args, http) as c:
        t = c.notebooks.ssh_ticket(args.server_id)
    base = _url(args)
    u = urlsplit(base)
    scheme = "wss" if u.scheme == "https" else "ws"
    path = t.get("path") or f"/api/v1/notebook-servers/{args.server_id}/ssh"
    url = f"{scheme}://{u.netloc}{path}?ticket={t['ticket']}"
    ws = (connect or _wsclient.WebSocket.connect)(url)
    rin = stdin if stdin is not None else sys.stdin.buffer
    rout = stdout if stdout is not None else sys.stdout.buffer
    done = threading.Event()

    def up() -> None:
        try:
            while not done.is_set():
                data = rin.read1(65536) if hasattr(rin, "read1") else rin.read(65536)
                if not data:
                    break
                ws.send(data)
        except OSError:
            pass
        finally:
            done.set()
            try:
                ws.close()
            except OSError:
                pass

    th = threading.Thread(target=up, daemon=True)
    th.start()
    try:
        while True:
            msg = ws.recv()
            if msg is None:
                break
            rout.write(msg)
            rout.flush()
    except OSError:
        pass
    finally:
        done.set()
        ws.close()
    return 0


def cmd_code(args: argparse.Namespace, out: TextIO, http: httpx.Client | None, opener: Callable[[str], Any]) -> int:
    with _client(args, http) as c:
        info = c.notebooks.connect(args.server_id)
        if not (info.get("vscode") or {}).get("available"):
            raise CliError("this server runs JupyterLab; start one with: mymlflow servers start --flavor code-server")
        url = c.notebooks.open_server(args.server_id)["url"]
    print(url, file=out)
    if not args.no_browser:
        try:
            opener(url)
        except Exception:  # noqa: BLE001 - the printed address is enough
            pass
    return 0


__all__ = [name for name in dir() if name.startswith("cmd_")] + ["start_with_ssh", "_pack"]
