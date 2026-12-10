"""Shared helpers of the monitoring v2 / explanation / Responsible AI integration tests.

Same pattern as ``test_whatif_api``: a real model is trained through
``/pipeline-specs/{spec}/execute`` with inline data (so every route works on real
artifacts), then a ``Pipeline`` + ``Deployment`` row is inserted for the deployment routes.
The classifier answers "yes" when ``income - 1.5 * debt`` is high (noise inputs: ``age``,
``region``), so :func:`mixed_rows` gives rows with a known answer.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
from _project_world import World, make_world
from _timeouts import scaled


def frame(task: str = "classification", n: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    income = rng.normal(50, 15, n)
    debt = rng.normal(20, 8, n)
    if task == "regression":
        y = (3 * income - 2 * debt + rng.normal(0, 5, n)).round(2)
    else:
        y = np.where(income - 1.5 * debt + rng.normal(0, 3, n) > 25, "yes", "no")
    return pd.DataFrame(
        {
            "income": income.round(1),
            "debt": debt.round(1),
            "age": rng.integers(20, 70, n),
            "region": rng.choice(["north", "south"], n),
            "y": y,
        }
    )


def relax_limits() -> None:
    """Raise the per-user rate limits so a test is not throttled by accident."""
    from pycaret_server.config import get_settings

    s = get_settings()
    s.rate_limit_rai = 1000
    s.rate_limit_explain = 1000
    s.rate_limit_monitor_run = 1000


def train(client, task: str = "classification") -> World:
    """A world whose ``run`` / ``trial`` are a really trained linear model."""
    w = make_world(client)
    h = w.h("admin")
    if task == "regression":
        r = client.post(
            f"/api/v1/projects/{w.project}/pipeline-specs",
            json={
                "name": "R",
                "task": "regression",
                "target_column": "y",
                "steps": [],
                "model_selection": {"mode": "single", "model_id": "lr"},
            },
            headers=h,
        )
        assert r.status_code < 300, r.text
        w.spec = r.json()["id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{w.spec}/execute",
        json={"data_inline": frame(task).to_dict("records")},
        headers=h,
    )
    assert r.status_code < 300, r.text
    run = r.json().get("run_id") or r.json()["id"]
    deadline = time.time() + scaled(180)
    status = "queued"
    while time.time() < deadline:
        status = client.get(f"/api/v1/runs/{run}", headers=h).json()["status"]
        if status not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert status == "succeeded", status
    trials = client.get(f"/api/v1/runs/{run}/trials", headers=h).json()
    trials = trials["items"] if isinstance(trials, dict) else trials
    w.run = run
    w.trial = next(t for t in trials if t["model_id"] == "lr" and not t.get("is_baseline"))["id"]
    relax_limits()
    return w


def make_deployment(
    w: World, slug: str = "mon-dep", auth_mode: str = "workspace", live_days: int = 10
) -> str:
    """Pipeline + active deployment of the trained trial, live since ``live_days`` ago."""
    from pycaret_server.db import Deployment, Pipeline, Trial
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        t = db.get(Trial, w.trial)
        p = Pipeline(
            workspace_id=w.ws,
            name="mon",
            stored_path=t.stored_path,
            origin_run_id=w.run,
            created_by=w.ids["admin"],
        )
        db.add(p)
        db.flush()
        t.fitted_pipeline_id = p.id
        d = Deployment(
            workspace_id=w.ws,
            pipeline_id=p.id,
            endpoint_slug=slug,
            status="active",
            auth_mode=auth_mode,
            created_by=w.ids["admin"],
            live_since=datetime.now(UTC) - timedelta(days=live_days),
        )
        db.add(d)
        db.commit()
        return d.id


def set_auth_mode(dep: str, mode: str) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(Deployment, dep).auth_mode = mode
        db.commit()


def mixed_rows(n_yes: int, n_no: int) -> list[dict]:
    """Rows the model answers "yes" (high income, low debt) and "no" (the opposite)."""
    rows = []
    for i in range(n_yes):
        rows.append(
            {
                "income": 85.0 + i * 0.5,
                "debt": 5.0 + i * 0.2,
                "age": 30 + i,
                "region": "north" if i % 2 == 0 else "south",
            }
        )
    for i in range(n_no):
        rows.append(
            {
                "income": 20.0 + i * 0.5,
                "debt": 40.0 - i * 0.2,
                "age": 30 + i,
                "region": "north" if i % 2 == 0 else "south",
            }
        )
    return rows


def predict(w: World, slug: str, rows: list[dict], who: str | None = "admin", query: str = "", **extra):
    headers = w.h(who) if who else {}
    return w.client.post(
        f"/api/v1/deployments/{slug}/predict{query}", json={"rows": rows, **extra}, headers=headers
    )


def predict_ok(w: World, slug: str, rows: list[dict], who: str | None = "admin", query: str = "", **extra) -> dict:
    r = predict(w, slug, rows, who, query, **extra)
    assert r.status_code == 200, r.text
    return r.json()


def day0() -> datetime:
    """Start of today (UTC): the monitoring day windows are aligned to it."""
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def place_logs(request_ids: list[str], days_ago: int) -> None:
    """Move prediction logs to noon of the day ``days_ago`` days before today (a past window)."""
    from sqlalchemy import select

    from pycaret_server.db import PredictionLog
    from pycaret_server.db import session as sess_mod

    when = day0() - timedelta(days=days_ago) + timedelta(hours=12)
    with sess_mod.session_factory() as db:
        logs = db.scalars(select(PredictionLog).where(PredictionLog.request_id.in_(request_ids))).all()
        assert len(logs) == len(request_ids)
        for log in logs:
            log.created_at = when
        db.commit()


def monitor_url(dep: str, tail: str = "") -> str:
    return f"/api/v1/deployments/{dep}/model-monitor{tail}"


def put_monitor(w: World, dep: str, cfg: dict, who: str = "admin"):
    return w.client.put(monitor_url(dep), json=cfg, headers=w.h(who))


def base_cfg(**kw) -> dict:
    """Small thresholds so a dozen rows make a window worth judging."""
    return {
        "enabled": True,
        "granularity": "day",
        "min_rows": 10,
        "min_labelled": 5,
        "label_delay_hours": 0,
        **kw,
    }


def rule(**kw) -> dict:
    return {"name": "r", "metric": "positive_rate", "comparator": "gt", "threshold": 0.5, **kw}
