"""``mymlflow``: sign in from a terminal, drive notebook servers and jobs, set up a local IDE.

    mymlflow login [--url https://app.example.com]     browser approval (device flow), stores a 30-day key
    mymlflow whoami | logout
    mymlflow servers list|start|stop|open
    mymlflow runs submit NOTEBOOK_ID -p alpha=0.1 --wait
    mymlflow ide devcontainer | vscode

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
from mlflow_es.errors import MlflowEsError

DEFAULT_URL = "https://app.mymlflow.com"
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
            s = nb.start_server(
                _workspace(args), size=args.size, flavor=args.flavor, access=args.access, wait=args.wait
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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mymlflow", description=__doc__.split("\n\n")[0])
    p.add_argument("--url", help="server address (default: $MLFLOW_ES_URL, the saved one, or app.mymlflow.com)")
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
) -> int:
    out = out or sys.stdout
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
        return cmd_ide(args, out)
    except (CliError, MlflowEsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def entry() -> None:  # pragma: no cover - console script
    sys.exit(main())


if __name__ == "__main__":  # pragma: no cover
    entry()
