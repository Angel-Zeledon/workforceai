"""``mymlflow``: sign in from a terminal, drive notebook servers and jobs, set up a local IDE.

    mymlflow login [--url https://app.example.com]     browser approval (device flow), stores a 30-day key
    mymlflow whoami | logout
    mymlflow servers list|start|stop|open
    mymlflow runs submit NOTEBOOK_ID -p alpha=0.1 --wait
    mymlflow ide devcontainer | vscode

Code-first workflow (a ``mymlflow.yaml`` or ``MLproject`` file in the folder)::

    mymlflow init                                      write a starter mymlflow.yaml
    mymlflow run [-P lr=0.1] [--git-ref main]          package the folder or a git ref, submit, stream logs
    mymlflow submit                                    the same, return at once (--wait to block)
    mymlflow logs JOB_ID [-f]  |  jobs list|get|cancel|retry
    mymlflow runs list|get  |  artifacts list|get RUN_ID  |  models list|versions|packages  |  envs
    mymlflow servers start --flavor code-server --ssh  then  mymlflow code|ssh|ssh-config SERVER_ID

Credentials live in ``~/.config/mymlflow/credentials.json`` (owner-only); the SDK reads the same file, so
``Client()`` works in any script afterwards. Standard library + httpx only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import webbrowser
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TextIO

import httpx

from mlflow_es import Client
from mlflow_es.credentials import (
    credentials_path,
    delete_credentials,
    read_credentials,
    write_credentials,
)
from mlflow_es._pack import PackError
from mlflow_es._wsclient import WebSocketError
from mlflow_es.errors import MlflowEsError
from mlflow_es.project import ProjectError

DEFAULT_URL = "https://labs.mymlflow.com"
API = "/api/v1"


class CliError(Exception):
    """A failure shown as one line (exit code 1)."""


def _url(args: argparse.Namespace) -> str:
    stored = read_credentials()
    return (args.url or os.environ.get("MLFLOW_ES_URL") or stored.get("url") or DEFAULT_URL).rstrip("/")


def _client(args: argparse.Namespace, http: httpx.Client | None) -> Client:
    try:
        return Client(_url(args), http_client=http)
    except MlflowEsError as exc:
        raise CliError(f"{exc}. Run `mymlflow login` first.") from exc


def _workspace(args: argparse.Namespace) -> str:
    ws = getattr(args, "workspace", None) or os.environ.get("MLFLOW_ES_WORKSPACE_ID") or read_credentials().get(
        "workspace_id"
    )
    if not ws:
        raise CliError("no workspace: pass --workspace or set MLFLOW_ES_WORKSPACE_ID")
    return ws


# ------------------------------------------------------------------ login


def cmd_login(
    args: argparse.Namespace,
    out: TextIO,
    http: httpx.Client | None,
    sleep: Callable[[float], None],
    opener: Callable[[str], Any],
) -> int:
    base = _url(args)
    own = http is None
    cl = http or httpx.Client(base_url=base, timeout=30.0)
    try:
        r = cl.post(f"{base}{API}/auth/device/code", json={"client_name": "mymlflow-cli"})
        if r.status_code >= 400:
            raise CliError(f"could not start the sign-in (HTTP {r.status_code})")
        info = r.json()
        uri = info.get("verification_uri") or f"{base}/device"
        print(f"Open {uri} and enter the code: {info['user_code']}", file=out)
        try:
            if not args.no_browser:
                opener(uri)
        except Exception:  # noqa: BLE001 - the printed URL is enough
            pass
        interval = max(1, int(info.get("interval", 5)))
        deadline = time.monotonic() + int(info.get("expires_in", 600))
        while True:
            sleep(interval)
            if time.monotonic() > deadline:
                raise CliError("the code expired; run `mymlflow login` again")
            p = cl.post(f"{base}{API}/auth/device/token", json={"device_code": info["device_code"]})
            if p.status_code == 200:
                body = p.json()
                break
            code = _code(p)
            if code == "device_authorization_pending":
                continue
            if code == "device_slow_down":
                interval += 5
                continue
            if code == "device_access_denied":
                raise CliError("the sign-in was denied in the browser")
            if code in ("device_code_expired", "device_code_invalid"):
                raise CliError("the code expired; run `mymlflow login` again")
            raise CliError(f"sign-in failed (HTTP {p.status_code})")
    finally:
        if own:
            cl.close()
    data = {"api_key": body["api_key"], "url": base}
    ws = getattr(args, "workspace", None)
    if ws:
        data["workspace_id"] = ws
    path = write_credentials(data)
    who = (body.get("user") or {}).get("email") or "your account"
    print(f"Signed in as {who}. Key valid until {body.get('expires_at', '?')}. Saved to {path}", file=out)
    return 0


def _code(resp: httpx.Response) -> str | None:
    try:
        c = resp.json().get("code")
    except (ValueError, AttributeError):
        return None
    return c if isinstance(c, str) else None


def cmd_logout(args: argparse.Namespace, out: TextIO) -> int:
    print("Signed out." if delete_credentials() else "You were not signed in.", file=out)
    return 0


def cmd_whoami(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        me = c.auth.me()
    print(f"{me.email} ({_url(args)})", file=out)
    return 0


# ------------------------------------------------------------------ servers, runs


def _kv(items: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for it in items:
        if "=" not in it:
            raise CliError(f"parameter {it!r} must look like name=value")
        k, _, v = it.partition("=")
        try:
            out[k] = json.loads(v)  # 3 -> 3, true -> True, "x" -> x, [1,2] -> list
        except ValueError:
            out[k] = v
    return out


def cmd_servers(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    with _client(args, http) as c:
        nb = c.notebooks
        if args.action == "list":
            for s in nb.list_servers(_workspace(args)):
                print(f"{s.id}  {s.status:<9} {s.size:<9} {s.flavor}  idle-stop in {s.idle_stop_in_seconds}s", file=out)
        elif args.action == "start":
            from mlflow_es import cli_devx

            keys = cli_devx.start_with_ssh(args)
            extra = {"ssh_public_keys": keys} if keys else {}
            s = nb.start_server(
                _workspace(args), size=args.size, flavor=args.flavor, access=args.access, wait=args.wait, **extra
            )
            print(f"{s.id}  {s.status}", file=out)
        elif args.action == "stop":
            s = nb.stop_server(args.server_id)
            print(f"{s.id}  {s.status}", file=out)
        elif args.action == "open":
            o = nb.open_server(args.server_id)
            print(o["url"], file=out)
    return 0


def cmd_runs(args: argparse.Namespace, out: TextIO, http: httpx.Client | None) -> int:
    if args.action in ("list", "get"):
        from mlflow_es import cli_devx

        return cli_devx.cmd_runs_list(args, out, http) if args.action == "list" else cli_devx.cmd_runs_get(args, out, http)
    with _client(args, http) as c:
        run = c.notebooks.submit_run(
            args.notebook_id, parameters=_kv(args.param or []), version=args.version, wait=args.wait,
            timeout=args.timeout,
        )
        print(f"{run.id}  {run.status}", file=out)
        if args.wait and args.output:
            Path(args.output).write_bytes(c.notebooks.run_output(run.id))
            print(f"Executed notebook saved to {args.output}", file=out)
    return 0


# ------------------------------------------------------------------ IDE


DEVCONTAINER = {
    "name": "mymlflow SDK",
    "image": "mcr.microsoft.com/devcontainers/python:3.12",
    "postCreateCommand": "pip install mlflow-es",
    "remoteEnv": {"MLFLOW_ES_URL": "${localEnv:MLFLOW_ES_URL}", "MLFLOW_ES_API_KEY": "${localEnv:MLFLOW_ES_API_KEY}"},
    "customizations": {"vscode": {"extensions": ["ms-python.python", "ms-toolsai.jupyter"]}},
}

ENV_EXAMPLE = (
    "# Copy to .env (never commit it). Create a key under Settings > API keys,\n"
    "# or run `mymlflow login` on the host and read ~/.config/mymlflow/credentials.json.\n"
    "MLFLOW_ES_URL=https://app.example.com\n"
    "MLFLOW_ES_API_KEY=\n"
    "MLFLOW_ES_WORKSPACE_ID=\n"
)

VSCODE_SNIPPET = {
    "python.envFile": "${workspaceFolder}/.env",
    "jupyter.runStartupCommands": ["from mlflow_es import Client; client = Client()"],
}


def cmd_ide(args: argparse.Namespace, out: TextIO) -> int:
    if args.target == "devcontainer":
        root = Path(args.dir) / ".devcontainer"
        root.mkdir(parents=True, exist_ok=True)
        dc = root / "devcontainer.json"
        if dc.exists() and not args.force:
            raise CliError(f"{dc} exists; pass --force to overwrite")
        dc.write_text(json.dumps(DEVCONTAINER, indent=2) + "\n", encoding="utf-8")
        (Path(args.dir) / ".env.example").write_text(ENV_EXAMPLE, encoding="utf-8")
        print(f"Wrote {dc} and .env.example", file=out)
    else:
        print(json.dumps(VSCODE_SNIPPET, indent=2), file=out)
    return 0


# ------------------------------------------------------------------ parser


def _add_devx_parsers(sub: Any) -> None:
    def job_flags(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("path", nargs="?", default=".", help="project folder (default: the current one)")
        sp.add_argument("-f", "--file", help="project file (default: mymlflow.yaml or MLproject)")
        sp.add_argument("-e", "--entry-point", help="entry point to run (default: main)")
        sp.add_argument("-P", "--param", action="append", metavar="NAME=VALUE", help="override a declared parameter")
        sp.add_argument("-E", "--env-var", action="append", metavar="NAME=VALUE", help="extra environment variable")
        sp.add_argument("--project", help="platform project (id or name)")
        sp.add_argument("--env", metavar="NAME[:VERSION]", help="use an existing environment")
        sp.add_argument("--git-ref", help="package this git ref of the local repository (not your uncommitted changes)")
        sp.add_argument("--repository", help="run a linked git repository (id); needs --ref")
        sp.add_argument("--ref", help="branch, tag or commit for --repository")
        sp.add_argument("--subdir", help="folder of the code to run from")
        sp.add_argument("--gpus", type=int)
        sp.add_argument("--cpus", type=int)
        sp.add_argument("--memory", type=float, metavar="GB")
        sp.add_argument("--nodes", type=int, help="machines (torchrun)")
        sp.add_argument("--agent", action="append", metavar="AGENT_ID", help="pin a compute agent (one per node)")
        sp.add_argument("--name")
        sp.add_argument("--timeout", type=int, metavar="MINUTES")
        sp.add_argument("--retries", type=int)
        sp.add_argument("--register", metavar="MODEL", help="register the output package under this model name")
        sp.add_argument("--exclude", action="append", metavar="PATTERN", help="more files to leave out of the upload")
        sp.add_argument("--include-secrets-files", action="store_true",
                        help="also upload .env files and private keys (warns; they are left out by default)")
        sp.add_argument("--dry-run", action="store_true", help="show what would run; upload nothing")
        sp.add_argument("--cancel-on-interrupt", action="store_true", help="Ctrl-C cancels the job (default: detach)")
        sp.add_argument("--wait-timeout", type=float, default=24 * 3600.0)

    r = sub.add_parser("run", help="package this folder, run it on a compute agent and stream the logs")
    job_flags(r)
    r.add_argument("--detach", action="store_true", help="submit and return at once")
    r.add_argument("--wait", action="store_true", help=argparse.SUPPRESS)
    s = sub.add_parser("submit", help="like run, but return at once (--wait to block without logs)")
    job_flags(s)
    s.add_argument("--wait", action="store_true")
    s.set_defaults(detach=True)
    lg = sub.add_parser("logs", help="logs of a training job")
    lg.add_argument("job_id")
    lg.add_argument("-f", "--follow", action="store_true")
    lg.add_argument("--tail", type=int, default=0, metavar="N")
    lg.add_argument("--node", type=int)
    lg.add_argument("--poll", type=float, default=2.0)
    jb = sub.add_parser("jobs", help="training jobs")
    jsub = jb.add_subparsers(dest="action", required=True)
    jl = jsub.add_parser("list")
    jl.add_argument("--project")
    jl.add_argument("--status")
    jl.add_argument("--limit", type=int, default=20)
    for name in ("get", "cancel", "retry"):
        jsub.add_parser(name).add_argument("job_id")
    ar = sub.add_parser("artifacts", help="files of a tracking run")
    asub = ar.add_subparsers(dest="action", required=True)
    al = asub.add_parser("list")
    al.add_argument("run_id")
    al.add_argument("path", nargs="?")
    ag = asub.add_parser("get", help="download a file or folder")
    ag.add_argument("run_id")
    ag.add_argument("path", nargs="?", default="")
    ag.add_argument("-o", "--output", help="folder to save into (default: here)")
    md = sub.add_parser("models", help="registry")
    msub = md.add_subparsers(dest="action", required=True)
    msub.add_parser("list")
    mv = msub.add_parser("versions")
    mv.add_argument("model", help="model name or id")
    msub.add_parser("packages", help="model packages (trained by jobs or imported)")
    sub.add_parser("envs", help="training environments of the workspace")
    ini = sub.add_parser("init", help="write a starter mymlflow.yaml")
    ini.add_argument("path", nargs="?", default=".")
    ini.add_argument("--force", action="store_true")
    ssh = sub.add_parser("ssh", help="log in to a notebook server over SSH")
    ssh.add_argument("server_id")
    ssh.add_argument("-i", "--identity", help="private key file")
    ssh.add_argument("ssh_args", nargs=argparse.REMAINDER, help="command to run, after --")
    sc = sub.add_parser("ssh-config", help="print an ~/.ssh/config block for VS Code Remote-SSH")
    sc.add_argument("server_id")
    sc.add_argument("-i", "--identity")
    sp_ = sub.add_parser("ssh-proxy", help="ProxyCommand used by ssh (do not run by hand)")
    sp_.add_argument("server_id")
    co = sub.add_parser("code", help="open a code-server notebook server (VS Code in the browser)")
    co.add_argument("server_id")
    co.add_argument("--no-browser", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mymlflow", description=__doc__.split("\n\n")[0])
    p.add_argument("--url", help="server address (default: $MLFLOW_ES_URL, the saved one, or labs.mymlflow.com)")
    p.add_argument("--workspace", help="workspace id (default: $MLFLOW_ES_WORKSPACE_ID or the saved one)")
    sub = p.add_subparsers(dest="cmd", required=True)
    lg = sub.add_parser("login", help="sign in through the browser")
    lg.add_argument("--no-browser", action="store_true", help="only print the address and code")
    sub.add_parser("logout", help="forget the saved key")
    sub.add_parser("whoami", help="show who the saved key belongs to")
    sv = sub.add_parser("servers", help="notebook servers on your compute agents")
    ssub = sv.add_subparsers(dest="action", required=True)
    ssub.add_parser("list")
    st = ssub.add_parser("start")
    st.add_argument("--size", default="small")
    st.add_argument("--flavor", default="jupyterlab", choices=["jupyterlab", "code-server"])
    st.add_argument("--access", default="full", choices=["full", "read_only"])
    st.add_argument("--wait", action="store_true")
    st.add_argument("--ssh", action="store_true", help="turn on SSH (uses ~/.ssh/id_*.pub)")
    st.add_argument("--ssh-key", action="append", metavar="PATH.pub", help="public key to authorize (repeatable)")
    for name in ("stop", "open"):
        sp = ssub.add_parser(name)
        sp.add_argument("server_id")
    rn = sub.add_parser("runs", help="notebook jobs")
    rsub = rn.add_subparsers(dest="action", required=True)
    sb = rsub.add_parser("submit", help="run a notebook with parameters on a compute agent")
    sb.add_argument("notebook_id")
    sb.add_argument("-p", "--param", action="append", metavar="NAME=VALUE")
    sb.add_argument("--version", type=int)
    sb.add_argument("--wait", action="store_true")
    sb.add_argument("--timeout", type=float, default=3600.0)
    sb.add_argument("-o", "--output", help="save the executed notebook here (with --wait)")
    lr = rsub.add_parser("list", help="tracking runs of a project or experiment")
    lr.add_argument("--project")
    lr.add_argument("--experiment")
    lr.add_argument("--filter", help="e.g. \"metrics.acc > 0.9 AND params.model = 'rf'\"")
    lr.add_argument("--order-by", action="append", metavar="FIELD [ASC|DESC]")
    lr.add_argument("--limit", type=int, default=20)
    gr = rsub.add_parser("get", help="one tracking run: params and final metrics")
    gr.add_argument("run_id")
    _add_devx_parsers(sub)
    ide = sub.add_parser("ide", help="local IDE setup")
    ide.add_argument("target", choices=["devcontainer", "vscode"])
    ide.add_argument("--dir", default=".")
    ide.add_argument("--force", action="store_true")
    return p


def main(
    argv: Sequence[str] | None = None,
    *,
    out: TextIO | None = None,
    http: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
    opener: Callable[[str], Any] = webbrowser.open,
    err: TextIO | None = None,
) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "login":
            return cmd_login(args, out, http, sleep, opener)
        if args.cmd == "logout":
            return cmd_logout(args, out)
        if args.cmd == "whoami":
            return cmd_whoami(args, out, http)
        if args.cmd == "servers":
            return cmd_servers(args, out, http)
        if args.cmd == "runs":
            return cmd_runs(args, out, http)
        if args.cmd in _DEVX:
            return _devx_main(args, out, err, http, opener)
        return cmd_ide(args, out)
    except (CliError, MlflowEsError, ProjectError, PackError, WebSocketError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


_DEVX = {"run", "submit", "logs", "jobs", "artifacts", "models", "envs", "init", "ssh", "ssh-config", "ssh-proxy", "code"}


def _devx_main(
    args: argparse.Namespace, out: TextIO, err: TextIO, http: httpx.Client | None, opener: Callable[[str], Any]
) -> int:
    from mlflow_es import cli_devx as d

    c = args.cmd
    if c == "run":
        return d.cmd_run(args, out, err, http, follow=True)
    if c == "submit":
        return d.cmd_run(args, out, err, http, follow=False)
    if c == "logs":
        return d.cmd_logs(args, out, err, http)
    if c == "jobs":
        return d.cmd_jobs(args, out, http)
    if c == "artifacts":
        return d.cmd_artifacts(args, out, http)
    if c == "models":
        return d.cmd_models(args, out, http)
    if c == "envs":
        return d.cmd_envs(args, out, http)
    if c == "init":
        return d.cmd_init(args, out)
    if c == "ssh":
        args.ssh_args = [a for a in (args.ssh_args or []) if a != "--"]
        return d.cmd_ssh(args, out, http)
    if c == "ssh-config":
        return d.cmd_ssh_config(args, out, http)
    if c == "ssh-proxy":
        return d.cmd_ssh_proxy(args, http)
    return d.cmd_code(args, out, http, opener)


def entry() -> None:  # pragma: no cover - console script
    sys.exit(main())


if __name__ == "__main__":  # pragma: no cover
    entry()
