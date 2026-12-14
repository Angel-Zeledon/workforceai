"""Start a serving runtime process (``pycaret-server serving-runtime`` / ``python -m``).

Three ways to tell it what to serve:

- ``--manifest file.json``: ``{"models": [{"key", "path", "deployment_id"?, "workspace_id"?,
  "flavor"?, "batching"?}]}``; preloaded, the runtime is ready once all are loaded.
- ``--runtime-id ID``: the deployments attached to that serving runtime in the database
  (re-read every ``--refresh`` seconds: new deployments are loaded, promotions swapped in,
  detached ones unloaded).
- ``--pool``: nothing preloaded; serves whatever the gateway asks for (compose default:
  one shared, scalable pool).

The token comes from ``PYCARET_SERVING_RUNTIME_TOKEN`` (never from the command line,
so it does not show in ``ps``).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from pycaret_server.serving_runtime.app import RuntimeState, create_runtime_app
from pycaret_server.serving_runtime.logsink import LogSink
from pycaret_server.serving_runtime.models import Batching

_log = logging.getLogger("pycaret.serving_runtime")


def manifest_specs(path: str | Path) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise ValueError("manifest must be {\"models\": [...]} ")
    out = []
    for m in models:
        if not isinstance(m, dict) or not m.get("key") or not m.get("path"):
            raise ValueError("every manifest model needs a key and a path")
        out.append(m)
    return out


def db_specs(runtime_id: str) -> list[dict[str, Any]]:
    """The deployments a runtime serves, read from the database."""
    from sqlalchemy import select

    from pycaret_server.db import Deployment, Pipeline
    from pycaret_server.db import session as sess_mod
    from pycaret_server.serving_ops.models import DeploymentServing

    with sess_mod.session_factory() as db:
        rows = db.execute(
            select(DeploymentServing, Deployment, Pipeline)
            .join(Deployment, Deployment.id == DeploymentServing.deployment_id)
            .join(Pipeline, Pipeline.id == Deployment.pipeline_id)
            .where(
                DeploymentServing.runtime_id == runtime_id,
                DeploymentServing.mode == "dedicated",
                Deployment.status == "active",
            )
        ).all()
        return [
            {
                "key": d.endpoint_slug,
                "path": p.stored_path,
                "deployment_id": d.id,
                "workspace_id": d.workspace_id,
                "batching": {
                    "enabled": cfg.batching_enabled,
                    "max_rows": cfg.batch_max_rows,
                    "window_ms": cfg.batch_window_ms,
                },
            }
            for cfg, d, p in rows
        ]


def apply_specs(state: RuntimeState, specs: list[dict[str, Any]]) -> None:
    """Make the store hold exactly ``specs`` as its expected models (others stay lazy)."""
    wanted = {s["key"]: s for s in specs}
    store = state.store
    for key in list(store.expected - set(wanted)):
        store.unload(key)
    store.expected = set(wanted)
    for key, s in wanted.items():
        try:
            store.get(
                key,
                s["path"],
                batching=Batching.from_dict(s.get("batching")),
                deployment_id=s.get("deployment_id"),
                workspace_id=s.get("workspace_id"),
                flavor=s.get("flavor"),
            )
        except Exception:  # noqa: BLE001 - reported by /readyz, retried on the next refresh
            _log.warning("could not load %s", key, exc_info=True)


def build_state(args: argparse.Namespace) -> RuntimeState:
    from pycaret_server.config import get_settings

    settings = get_settings()
    token = os.environ.get("PYCARET_SERVING_RUNTIME_TOKEN") or (
        settings.serving_runtime_token.get_secret_value() if settings.serving_runtime_token else None
    )
    sink = None
    if args.log_predictions:
        from pycaret_server.db import session as sess_mod

        sink = LogSink(lambda: sess_mod.session_factory())
    return RuntimeState(
        token=token,
        metrics_open=bool(args.metrics_open or settings.serving_metrics_open),
        max_models=args.max_models or settings.serving_runtime_max_models,
        log_sink=sink,
        name=args.name or (args.runtime_id or "pool"),
    )


def _refresher(state: RuntimeState, runtime_id: str, every: float) -> None:
    while True:
        time.sleep(every)
        try:
            apply_specs(state, db_specs(runtime_id))
        except Exception:  # noqa: BLE001 - the next refresh retries
            _log.warning("refresh of runtime %s failed", runtime_id, exc_info=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="serving-runtime")
    add_arguments(parser)
    return run(parser.parse_args(argv))


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8040)
    src = p.add_mutually_exclusive_group()
    src.add_argument("--manifest", default=None, help="JSON file listing the models to serve")
    src.add_argument("--runtime-id", dest="runtime_id", default=None, help="serving runtime id (DB)")
    src.add_argument("--pool", action="store_true", help="serve whatever the gateway asks for")
    p.add_argument("--name", default=None, help="name shown by /healthz")
    p.add_argument("--max-models", dest="max_models", type=int, default=None)
    p.add_argument("--refresh", type=float, default=30.0, help="seconds between DB refreshes")
    p.add_argument("--metrics-open", dest="metrics_open", action="store_true")
    p.add_argument(
        "--log-predictions",
        dest="log_predictions",
        action="store_true",
        help="write direct calls to the monitoring store (needs PYCARET_DATABASE_URL)",
    )


def run(args: argparse.Namespace) -> int:
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    state = build_state(args)
    if not state.token:
        _log.error("PYCARET_SERVING_RUNTIME_TOKEN is not set: refusing to serve without a token")
        return 2
    if args.manifest:
        apply_specs(state, manifest_specs(args.manifest))
    elif args.runtime_id:
        try:
            apply_specs(state, db_specs(args.runtime_id))
        except Exception:  # noqa: BLE001 - /readyz stays 503 until a refresh works
            _log.warning("initial load of runtime %s failed", args.runtime_id, exc_info=True)
        threading.Thread(
            target=_refresher,
            args=(state, args.runtime_id, max(1.0, args.refresh)),
            name="serving-refresh",
            daemon=True,
        ).start()
    uvicorn.run(create_runtime_app(state), host=args.host, port=args.port, log_level="warning")
    return 0
