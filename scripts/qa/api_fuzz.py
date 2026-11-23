"""Careless-input fuzzer for every API route (local only, opt-in).

    python scripts/qa/api_fuzz.py --out fuzz.jsonl [--only substr] [--max-per-route N]
    python scripts/qa/api_fuzz.py --summary fuzz.jsonl

Builds one small two-tenant world (real upload, real training run, deployment,
batch job ...) on SQLite, then drives every OpenAPI route in process with bad
ids, bad query values, mutated bodies, malformed JSON and another tenant's ids.
Findings: an unhandled exception, a slow answer, a 2xx for an outsider, a 4xx
without a machine ``code``, or traceback text in a body.

SQLite is laxer than the Postgres used in production, so the harness also
raises where Postgres would: NUL bytes and lone surrogates in text, text longer
than its column, integers out of range, non-finite JSON, negative LIMIT/OFFSET.
Outbound connections are refused.
"""

from __future__ import annotations

import argparse
import collections
import io
import json
import logging
import math
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "packages" / "engine", ROOT / "services" / "api"):
    sys.path.insert(0, str(p))
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "LOKY_MAX_CPU_COUNT"):
    os.environ.setdefault(k, "1")

TMP = Path(tempfile.mkdtemp(prefix="apifuzz_"))
DB = TMP / "fuzz.db"
os.environ.update(
    PYCARET_DATABASE_URL=f"sqlite:///{DB.as_posix()}",
    PYCARET_JWT_SECRET="fuzz-secret-0123456789abcdef0123456789",
    PYCARET_ARTIFACT_DIR=str(TMP / "artifacts"),
    PYCARET_RATE_LIMIT_ENABLED="false",
    PYCARET_RUNS_BACKEND="inprocess",
    PYCARET_ALLOW_PUBLIC_SIGNUP="true",
)
SLOW_S = 5.0
UNKNOWN = "00000000-0000-4000-8000-000000000000"


# ------------------------------------------------------------ strict database


class PgWouldReject(Exception):
    """Postgres would refuse this statement."""


def install_strict(engine: Any) -> None:
    """Raise ``sqlalchemy.exc.DataError`` where Postgres would."""
    from sqlalchemy import JSON, Integer, String, event
    from sqlalchemy.exc import DataError
    from sqlalchemy.orm import Session

    def bad(what: str) -> None:
        raise DataError(f"pg: {what}", None, PgWouldReject(what))

    @event.listens_for(engine, "before_cursor_execute")
    def _cursor(conn, cur, stmt, params, ctx, many):  # noqa: ANN001
        for row in (params or ()) if many else [params or ()]:
            if not isinstance(row, (dict, tuple, list)):  # insertmanyvalues: flat params
                row = (row,)
            for v in row.values() if isinstance(row, dict) else row:
                if isinstance(v, str):
                    if "\x00" in v:
                        bad("NUL in text")
                    try:
                        v.encode("utf-8")
                    except UnicodeEncodeError:
                        bad("lone surrogate")
                elif isinstance(v, int) and not -(2**63) <= v < 2**63:
                    bad("bigint out of range")

    @event.listens_for(engine, "connect")
    def _fk(con, _rec):  # noqa: ANN001 - Postgres enforces foreign keys
        con.execute("PRAGMA foreign_keys=ON")

    @event.listens_for(Session, "before_flush")
    def _flush(session, _ctx, _inst):  # noqa: ANN001
        for obj in list(session.new) + list(session.dirty):
            for col in type(obj).__mapper__.columns:
                key = type(obj).__mapper__.get_property_by_column(col).key
                v = obj.__dict__.get(key)
                if v is None:
                    continue
                where = f"{type(obj).__name__}.{key}"
                if isinstance(col.type, JSON):
                    continue  # stored through pycaret_server.safe_json
                if isinstance(col.type, String):
                    if not isinstance(v, str):
                        bad(f"{type(v).__name__} in text {where}")
                    if col.type.length and len(v) > col.type.length:
                        bad(f"value too long for {where}")
                elif isinstance(col.type, Integer) and isinstance(v, int):
                    if not -(2**31) <= v < 2**31 and type(col.type).__name__ == "Integer":
                        bad(f"integer out of range in {where}")


def install_no_network() -> None:
    import socket

    real = socket.socket.connect

    def guarded(self, addr):  # noqa: ANN001
        if isinstance(addr, tuple) and str(addr[0]) not in ("127.0.0.1", "::1", "localhost"):
            raise ConnectionRefusedError("fuzz: network is off")
        return real(self, addr)

    socket.socket.connect = guarded
    real_dns = socket.getaddrinfo

    def dns(host, *a, **k):  # noqa: ANN001
        if host in (None, "localhost", "127.0.0.1", "::1") or re.fullmatch(r"[\d.]+", str(host)):
            return real_dns(host, *a, **k)
        raise socket.gaierror("fuzz: no dns")

    socket.getaddrinfo = dns


# ---------------------------------------------------------------------- world


class World:
    def __init__(self) -> None:
        from fastapi.testclient import TestClient
        from pycaret_server.db import session as sess_mod
        from pycaret_server.safe_json import dumps
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        self.engine = create_engine(
            os.environ["PYCARET_DATABASE_URL"],
            connect_args={"check_same_thread": False},
            json_serializer=dumps,
        )
        sess_mod.engine = self.engine
        sess_mod.session_factory = sessionmaker(
            bind=self.engine, autocommit=False, autoflush=False, expire_on_commit=False
        )
        self.sf = sess_mod.session_factory
        from pycaret_server.app import create_app
        from pycaret_server.db import Base

        Base.metadata.create_all(self.engine)
        install_strict(self.engine)
        self.app = create_app()
        self.exc: list[BaseException] = []
        # Outermost: see the exception before any error middleware does.
        self.client = TestClient(self._spy(self.app), raise_server_exceptions=False)
        self.client.__enter__()
        self.h: dict[str, dict] = {}
        self.uids: dict[str, str] = {}
        self.ids: dict[str, str] = {}
        self.b: dict[str, str] = {}
        self.build()
        self.snapshot()

    def _spy(self, app: Any) -> Any:
        async def wrapped(scope, receive, send):  # noqa: ANN001
            try:
                await app(scope, receive, send)
            except Exception as e:
                self.exc.append(e)
                raise

        return wrapped

    def must(self, method: str, url: str, who: str = "alice", **kw: Any) -> Any:
        r = self.client.request(method, "/api/v1" + url, headers=self.h.get(who, {}), **kw)
        if r.status_code >= 300:
            why = traceback.format_exception(self.exc[-1])[-6:] if self.exc else ""
            raise RuntimeError(f"world: {method} {url} -> {r.status_code} {r.text[:400]} {why}")
        return r.json() if r.content else None

    def soft(self, method: str, url: str, who: str = "alice", **kw: Any) -> Any:
        r = self.client.request(method, "/api/v1" + url, headers=self.h.get(who, {}), **kw)
        if r.status_code >= 300:
            print(f"  (world gap) {method} {url} -> {r.status_code} {r.text[:160]}", flush=True)
            return {}
        return r.json() if r.content else {}

    def user(self, name: str) -> str:
        from pycaret_server.auth import create_access_token
        from pycaret_server.db import User

        email = f"{name}@example.com"
        with self.sf() as db:
            u = User(email=email, display_name=name, password_hash="x", is_active=True)
            db.add(u)
            db.commit()
            uid = u.id
        tok = create_access_token(user_id=uid, email=email, is_superuser=False)
        self.h[name] = {"Authorization": f"Bearer {tok}"}
        self.uids[name] = uid
        return uid

    def tenant(self, who: str, csv: bytes) -> dict[str, str]:
        d: dict[str, str] = {}
        ws = self.must("POST", "/workspaces", who, json={"name": f"ws-{who}"})["id"]
        d["workspace_id"] = ws
        d["project_id"] = self.must(
            "POST", f"/workspaces/{ws}/projects", who, json={"name": "p"}
        )["id"]  # fmt: skip
        up = self.must(
            "POST", f"/workspaces/{ws}/data-sources/upload", who,
            data={"name": "churn"}, files={"file": ("churn.csv", csv, "text/csv")},
        )  # fmt: skip
        d["data_source_id"] = up["id"]
        self.must("POST", f"/data-sources/{up['id']}/refresh", who)
        d["dataset_id"] = self.must("GET", f"/data-sources/{up['id']}/datasets", who)[0]["id"]
        d["spec_id"] = self.must(
            "POST", f"/projects/{d['project_id']}/pipeline-specs", who,
            json={"name": "s", "task": "classification", "target_column": "y",
                  "dataset_id": d["dataset_id"], "steps": [],
                  "model_selection": {"mode": "single", "model_id": "lr"}},
        )["id"]  # fmt: skip
        spec = self.must("GET", f"/pipeline-specs/{d['spec_id']}", who)
        from pycaret_server.db import Deployment

        with self.sf() as db:
            dep = Deployment(
                workspace_id=ws, endpoint_slug=f"dep-{who}", status="active",
                auth_mode="workspace", created_by=self.uids[who],
            )  # fmt: skip
            db.add(dep)
            db.commit()
            d["deployment_id"] = dep.id
        d["family_id"], d["experiment_id"] = spec["family_id"], spec["experiment_id"]
        d["secret_id"] = self.soft(
            "POST", f"/workspaces/{ws}/secrets", who, json={"name": "k", "value": "v"}
        ).get("id", "")
        d["connection_id"] = self.soft(
            "POST", f"/workspaces/{ws}/connections", who,
            json={"name": "c", "kind": "http", "config": {"url": "https://example.com/a.csv"}},
        ).get("id", "")  # fmt: skip
        return d

    def build(self) -> None:
        import numpy as np
        import pandas as pd

        rng = np.random.default_rng(0)
        df = pd.DataFrame(
            {"a": rng.normal(size=60), "b": rng.normal(size=60), "c": rng.choice(["x", "z"], 60)}
        )
        df["y"] = (df["a"] + rng.normal(scale=0.5, size=60) > 0).map({True: "yes", False: "no"})
        csv = df.to_csv(index=False).encode()
        r = self.client.post(
            "/api/v1/setup/bootstrap",
            json={
                "email": "root@example.com",
                "password": "supersecret1",
                "workspace_name": "root",
            },
        )
        self.h["root"] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        uid = self.user("alice")
        self.user("bob")
        vic = self.user("vic")
        A = self.tenant("alice", csv)
        self.b = self.tenant("bob", csv)
        ws, pid = A["workspace_id"], A["project_id"]
        from pycaret_server.db import WorkspaceMember

        with self.sf() as db:
            db.add(WorkspaceMember(workspace_id=ws, user_id=vic, role="viewer"))
            db.commit()
        run = self.must(
            "POST",
            f"/pipeline-specs/{A['spec_id']}/execute",
            json={"data_source_id": A["data_source_id"]},
        )
        A["run_id"] = run.get("run_id") or run["id"]
        for _ in range(240):
            if self.must("GET", f"/runs/{A['run_id']}")["status"] not in ("queued", "running"):
                break
            time.sleep(0.5)
        trials = self.must("GET", f"/runs/{A['run_id']}/trials")
        trials = trials if isinstance(trials, list) else trials["items"]
        ok = [t for t in trials if t["status"] == "succeeded" and not t.get("is_baseline")]
        assert ok, trials
        A["trial_id"] = ok[0]["id"]
        pr = self.must(
            "POST", f"/runs/{A['run_id']}/trials/{A['trial_id']}/promote", json={"name": "m"}
        )
        A["pipeline_id"] = pr.get("pipeline_id") or pr["id"]
        rms = self.must("GET", f"/workspaces/{ws}/registered-models")
        A["model_id"] = (rms if isinstance(rms, list) else rms["items"])[0]["id"]
        vs = self.must("GET", f"/registered-models/{A['model_id']}/versions")
        A["version_id"] = (vs if isinstance(vs, list) else vs["items"])[0]["id"]
        dep = self.must(
            "POST", f"/pipelines/{A['pipeline_id']}/deployments",
            json={"name": "d", "endpoint_slug": "fuzz-dep", "auth_mode": "workspace"},
        )  # fmt: skip
        A["deployment_id"] = dep["id"]
        A["endpoint_slug"], A["deployment_ref"], A["model_name"] = "fuzz-dep", dep["id"], "m"
        row = {"a": 0.1, "b": 0.2, "c": "x"}
        self.must("POST", "/deployments/fuzz-dep/predict", json={"rows": [row]})
        A["batch_id"] = self.soft(
            "POST", f"/deployments/{dep['id']}/batch",
            files={"file": ("b.csv", df.drop(columns="y").to_csv(index=False).encode(), "text/csv")},
        ).get("id", "")  # fmt: skip
        A["report_id"] = self.soft(
            "POST", f"/deployments/{dep['id']}/drift-reports",
            json={"window_start": "2026-01-01T00:00:00Z", "window_end": "2026-01-02T00:00:00Z",
                  "drift_score": 0.2},
        ).get("id", "")  # fmt: skip
        ext = self.soft(
            "POST", f"/workspaces/{ws}/external-deployments",
            json={"name": "x", "trial_id": A["trial_id"], "platform": "other"},
        )  # fmt: skip
        A["external_id"] = ext.get("id") or (ext.get("deployment") or {}).get("id", "")
        A["comment_id"] = self.soft(
            "POST", f"/runs/{A['run_id']}/comments", json={"body": "hi"}
        ).get("id", "")
        A["webhook_id"] = self.soft(
            "POST", f"/workspaces/{ws}/webhooks",
            json={"url": "https://example.com/h", "event_types": ["run.succeeded"]},
        ).get("id", "")  # fmt: skip
        A["schedule_id"] = self.soft(
            "POST", f"/workspaces/{ws}/schedules",
            json={"kind": "dataset_refresh", "target_id": A["data_source_id"],
                  "schedule": {"interval_seconds": 86400}},
        ).get("id", "")  # fmt: skip
        A["repo_id"] = self.soft(
            "POST", f"/workspaces/{ws}/git-repositories",
            json={"provider": "github", "url": "https://github.com/a/b.git"},
        ).get("id", "")  # fmt: skip
        A["rule_id"] = self.soft(
            "POST", f"/workspaces/{ws}/alert-rules",
            json={"name": "r", "metric": "latency_p95", "comparator": "gt", "threshold": 1,
                  "destination_kind": "webhook", "destination_config": {}},
        ).get("id", "")  # fmt: skip
        A["approval_id"] = self.soft(
            "POST", f"/workspaces/{ws}/approvals",
            json={"target_kind": "registered_model_version", "target_id": A["version_id"],
                  "action": "promote"},
        ).get("id", "")  # fmt: skip
        A["notebook_id"] = self.soft("POST", f"/projects/{pid}/notebooks", json={"name": "n"}).get(
            "id", ""
        )
        A["analysis_id"] = self.soft(
            "POST", f"/projects/{pid}/analyses",
            json={"name": "an", "kind": "anova_oneway", "data_source_id": A["data_source_id"]},
        ).get("id", "")  # fmt: skip
        A["exp_template_id"] = self.soft(
            "POST", f"/workspaces/{ws}/experiment-templates",
            json={"name": "t", "task": "classification", "setup_params": {}},
        ).get("id", "")  # fmt: skip
        A["pipe_template_id"] = self.soft(
            "POST", f"/workspaces/{ws}/pipeline-templates",
            json={"name": "t", "task": "classification", "steps": [], "model_selection": {}},
        ).get("id", "")  # fmt: skip
        A["key_id"] = self.soft(
            "POST", "/auth/api-keys", json={"name": "k", "scopes": ["read"]}
        ).get("id", "")
        lib = self.soft("GET", f"/workspaces/{ws}/model-library")
        lib = lib if isinstance(lib, list) else lib.get("items", [])
        A["row_id"] = lib[0]["id"] if lib else ""
        A["user_id"] = uid
        self._seed_rows(A, uid)
        A.update(job_id=A["schedule_id"], kind="missing", column="a", metric="Accuracy")
        self.ids = A
        self.row = row
        self.csv = csv

    def _seed_rows(self, A: dict[str, str], uid: str) -> None:
        import hashlib
        from datetime import UTC, datetime, timedelta

        from pycaret_server.db import models as m

        now = datetime.now(UTC)
        with self.sf() as db:
            al = m.DriftAlert(
                workspace_id=A["workspace_id"], deployment_id=A["deployment_id"], status="open",
                psi_threshold=0.2, max_psi=0.5, first_seen_at=now, last_seen_at=now,
            )  # fmt: skip
            ns = m.NotebookSession(
                workspace_id=A["workspace_id"], notebook_id=A["notebook_id"], user_id=uid,
                status="stopped",
            )  # fmt: skip
            learner = m.AcademyLearner(
                email="l@example.com", name="L", locale="en", email_verified_at=now
            )
            db.add_all([al, ns, learner])
            db.flush()
            co = m.LLMConsultation(
                workspace_id=A["workspace_id"], type="pipeline_suggestion", provider="fake",
                model_name="f", prompt="p", response_json={}, created_by=uid,
            )  # fmt: skip
            db.add(co)
            tok = "lrn_fuzz-academy-token"
            db.add(
                m.AcademySession(
                    learner_id=learner.id,
                    expires_at=now + timedelta(days=1),
                    token_hash=hashlib.sha256(tok.encode()).hexdigest(),
                )  # fmt: skip
            )
            db.commit()
            A["alert_id"], A["session_id"], A["consultation_id"] = al.id, ns.id, co.id
        self.h["learner"] = {"Authorization": f"Bearer {tok}"}

    # -- isolation between routes: every route starts from the same database
    @staticmethod
    def _copy_db(src: Path, dst: Path) -> None:
        import contextlib
        import sqlite3

        with contextlib.closing(sqlite3.connect(src, timeout=60)) as a:
            with contextlib.closing(sqlite3.connect(dst, timeout=60)) as b:
                a.backup(b)

    def snapshot(self) -> None:
        self.engine.dispose()
        self._copy_db(DB, TMP / "snap.db")
        shutil.copytree(TMP / "artifacts", TMP / "snap_art", dirs_exist_ok=True)

    def restore(self) -> None:
        self.engine.dispose()
        self._copy_db(TMP / "snap.db", DB)
        shutil.copytree(TMP / "snap_art", TMP / "artifacts", dirs_exist_ok=True)


# ------------------------------------------------------------------ baselines

#: Routes whose body has no schema (``dict``): a valid example to mutate.
UNTYPED: dict[str, Any] = {
    "POST /workspaces/{workspace_id}/data-sources": {"name": "n1", "kind": "http", "description": "d", "config": {"url": "https://example.com/x.csv"}},
    "POST /workspaces/{workspace_id}/secrets": {"name": "n1", "value": "v", "kind": "opaque"},
    "POST /workspaces/{workspace_id}/connections": {"name": "n1", "kind": "postgres", "config": {"host": "h", "port": 5432, "database": "d"}, "secret_id": "@secret_id"},
    "POST /workspaces/{workspace_id}/git-repositories": {"provider": "github", "url": "https://github.com/a/c.git", "default_branch": "main", "path_prefix": "p", "project_id": "@project_id", "secret_id": "@secret_id", "enabled": True, "auto_publish": False},
    "PATCH /workspaces/{workspace_id}/git-repositories/{repo_id}": {"url": "https://github.com/a/d.git", "default_branch": "main", "path_prefix": "p", "project_id": "@project_id", "secret_id": "@secret_id", "enabled": True, "auto_publish": True, "provider": "github"},
    "POST /git-repositories/{repo_id}/publish": {"project_id": "@project_id", "run_id": "@run_id", "branch": "b", "message": "m"},
    "POST /workspaces/{workspace_id}/registered-models": {"name": "n1", "description": "d", "project_id": "@project_id", "tags": ["t"], "owner_user_id": "@user_id"},
    "POST /registered-models/{model_id}/versions/{version_id}/promote": {"status": "production", "set_current": True},
    "POST /registered-models/{model_id}/versions/{version_id}/request-promotion": {"status": "production", "required_approvals": 1, "note": "n"},
    "POST /workspaces/{workspace_id}/alert-rules": {"name": "n", "metric": "latency_p95", "comparator": "gt", "threshold": 1.0, "window_seconds": 300, "deployment_id": "@deployment_id", "destination_kind": "webhook", "destination_config": {"url": "https://example.com"}, "enabled": True},
    "PATCH /alert-rules/{rule_id}": {"enabled": True, "threshold": 2.0, "comparator": "lt", "window_seconds": 60, "destination_config": {}},
    "POST /deployments/{deployment_id}/metrics": {"metric": "accuracy", "value": 0.5, "ts": "2026-01-01T00:00:00Z", "count": 1, "extra": {}},
    "POST /workspaces/{workspace_id}/approvals": {"target_kind": "registered_model_version", "target_id": "@version_id", "action": "promote", "required_approvals": 1, "request_payload": {}},
    "POST /approvals/{approval_id}/approve": {"comment": "c", "reason": "r"},
    "POST /approvals/{approval_id}/reject": {"comment": "c", "reason": "r"},
    "POST /projects/{project_id}/notebooks": {"name": "n1", "kernel": "python3", "path": "notebooks/n1.ipynb", "description": "d", "tags": ["t"]},
    "PATCH /notebooks/{notebook_id}": {"name": "n1", "kernel": "python3", "description": "d", "tags": ["t"], "path": "notebooks/z.ipynb"},
    "POST /notebooks/{notebook_id}/sessions": {"idle_timeout_seconds": 60, "cpu_limit": 1.0, "memory_mb_limit": 256, "env": {"A": "b"}},
    "PUT /notebooks/{notebook_id}/content": {"content": {"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}},
    "POST /projects/{project_id}/analyses": {"name": "n1", "kind": "anova_oneway", "description": "d", "params": {}, "data_source_id": "@data_source_id"},
    "PATCH /analyses/{analysis_id}": {"name": "n1", "description": "d", "params": {}},
    "POST /analyses/{analysis_id}/run": {"params_override": {}, "data_source_id": "@data_source_id", "inline_csv": "a,b\n1,2\n3,4\n"},
    "POST /analyses/run-once": {"kind": "ols", "params": {"columns": ["a", "b"]}, "inline_csv": "a,b\n1,2\n3,4\n5,7\n"},
    "PATCH /runs/{run_id}/trials/{trial_id}": {"notes": "n"},
    "PATCH /trials/{trial_id}": {"name": "n", "notes": "n"},
    "POST /runs/{run_id}/trials/{trial_id}/promote": {"name": "m2", "description": "d", "tags": ["t"], "notes": "n"},
    "POST /runs/{run_id}/promote": {"name": "m2", "description": "d", "tags": ["t"], "trial_id": "@trial_id"},
    "POST /runs/{run_id}/trials/{trial_id}/tune": {"n_iter": 2, "optimize": "Accuracy", "fold": 3, "round": 4},
    "POST /runs/{run_id}/trials/{trial_id}/ensemble": {"method": "Bagging", "n_estimators": 2, "fold": 3},
    "POST /runs/{run_id}/trials/{trial_id}/predict": {"rows": [{"a": 1, "b": 2, "c": "x"}]},
    "POST /pipelines/{pipeline_id}/deployments": {"name": "d2", "endpoint_slug": "fuzz-dep2", "auth_mode": "workspace", "description": "d"},
    "POST /registered-models/{model_id}/versions/{version_id}/deployments": {"name": "d3", "endpoint_slug": "fuzz-dep3", "auth_mode": "workspace"},
    "POST /deployments/{deployment_id}/rollback": {"pipeline_id": "@pipeline_id", "version": 1},
    "POST /deployments/{endpoint_slug}/predict": {"rows": [{"a": 1, "b": 2, "c": "x"}]},
    "POST /inference/{workspace_id}/{model_name}/predict": {"rows": [{"a": 1, "b": 2, "c": "x"}]},
    "POST /external-deployments/{external_id}/predictions": {"records": [{"id": "1", "inputs": {"a": 1}, "prediction": "yes", "ts": "2026-01-01T00:00:00Z"}]},
    "POST /external-deployments/{external_id}/actuals": {"records": [{"id": "1", "actual": "yes"}]},
    "POST /workspaces/{workspace_id}/use-case-templates/{template_id}/use": {"project_id": "@project_id", "name": "u"},
    "POST /billing/stripe/webhook": {"id": "evt_1", "type": "x", "data": {"object": {}}},
    "POST /billing/onvo/webhook": {"type": "x", "data": {}},
    "POST /academy/me/exams/{course_id}/attempts": {"locale": "en"},
}  # fmt: skip

#: Typed routes: values the schema alone cannot guess.
VALUES: dict[str, Any] = {
    "email": "someone@example.com", "password": "longenough123", "new_password": "longenough456",
    "current_password": "supersecret1", "workspace_name": "w", "name": "nm", "task": "classification",
    "target": "y", "target_column": "y", "plan": "create", "model_id": "lr", "kind": "dataset_refresh",
    "schedule": {"interval_seconds": 86400}, "target_id": "@data_source_id", "role": "viewer",
    "url": "https://example.com/hook", "event_types": ["run.succeeded"], "secret_id": "@secret_id",
    "platform": "other", "decision": "accepted", "provider": "fake", "model_name": "fake-1",
    "window_start": "2026-01-01T00:00:00Z", "window_end": "2026-01-02T00:00:00Z", "drift_score": 0.5,
    "steps": [{"id": "s1", "type": "imputation", "columns": ["a"], "params": {"strategy": "mean"}}],
    "step_id": "s1", "model_selection": {"mode": "compare", "models": [{"id": "lr"}], "validation": {"strategy": "kfold", "folds": 3}},
    "available_columns": {"a": "numeric", "b": "numeric", "c": "categorical"}, "sample_name": "iris",
    "trial_ids": ["@trial_id"], "answers": {"q": ["a"]}, "rule": "r1", "goal": "predict churn",
    "data_inline": [{"a": 1, "y": 0}], "sklearn_dataset": "iris", "cron": "0 3 * * *",
    "psi_threshold": 0.2, "timeout_hours": 2.0, "margin": 0.1, "margin_type": "absolute", "resolve_ratio": 0.8,
    "scopes": ["read"], "accept_terms": True, "confirm_email": "nope@example.com", "code": "123456",
    "feature_drift_json": {"a": {"psi": 0.1}}, "feature_thresholds": {"a": 0.3}, "interval_seconds": 3600,
    "setup_params": {"fold": 3}, "plan_params": {}, "filters": {}, "custom_params": {"C": 1}, "locale": "en",
    "table": "t", "query": "select 1", "consent": True, "started_at": 1, "submitted_at": 9999999999999,
    "team_size": "1-5", "subscription_id": "sub_1", "token": "x" * 32, "refresh_token": "x" * 32,
    "method": "soft", "meta_learner": "lr", "primary_metric": "Accuracy",
}  # fmt: skip

QUERY: dict[str, Any] = {
    "task": "classification",
    "limit": 5,
    "offset": 0,
    "column": "a",
    "folds": 3,
}

LONG = "x" * 20000
BAD: list[tuple[str, Any]] = [
    ("null", None), ("empty", ""), ("space", "   "), ("long", LONG), ("300", "n" * 300),
    ("nul", "a\x00b"), ("surrogate", "\ud800"), ("emoji", "\U0001f600‮́ ñ"),
    ("html", "<script>'\";--"), ("neg", -1), ("zero", 0), ("int32", 2**31), ("int64", 2**63),
    ("huge", 10**400), ("1e308", 1e308), ("nan", math.nan), ("inf", math.inf), ("float", 1.5),
    ("true", True), ("strnum", "12"), ("list", []), ("list1", [None]), ("listlist", [[1], {"a": 1}]),
    ("dict", {}), ("dict1", {"a": {"b": [None]}}), ("liststr", ["x", "x"]), ("unknown", UNKNOWN),
    ("traverse", "../../etc/passwd"),
]  # fmt: skip
BAD_QUERY = ["", " ", "-1", "0", "99999999999999999999", "nan", "1e999", "abc", "a\x00b", "é😀", "x" * 3000,
             "true", UNKNOWN, "a,b", "'; drop--", "2026-99-99", "2026-01-01T00:00:00"]  # fmt: skip
BAD_ID = [
    UNKNOWN,
    "x",
    "%00",
    "a%00b",
    "%F0%9F%98%80",
    "y" * 600,
    "..%2F..",
    "-1",
    "%20",
    "null",
    "%ff",
]


def resolve(v: Any, w: World) -> Any:
    if isinstance(v, str) and v.startswith("@"):
        return w.ids.get(v[1:], "")
    if isinstance(v, list):
        return [resolve(x, w) for x in v]
    if isinstance(v, dict):
        return {k: resolve(x, w) for k, x in v.items()}
    return v


def example(schema: dict, comps: dict, name: str, w: World, depth: int = 0) -> Any:
    if name in VALUES:
        return resolve(VALUES[name], w)
    if name in w.ids and w.ids[name]:
        return w.ids[name]
    if "$ref" in schema:
        schema = comps[schema["$ref"].split("/")[-1]]
    if "anyOf" in schema:
        opts = [o for o in schema["anyOf"] if o.get("type") != "null"]
        return example(opts[0], comps, name, w, depth) if opts else None
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    t = schema.get("type")
    if t == "object":
        if depth > 3:
            return {}
        return {
            k: example(v, comps, k, w, depth + 1) for k, v in schema.get("properties", {}).items()
        }
    if t == "array":
        return []
    if t == "integer":
        return max(int(schema.get("minimum", 1)), 1)
    if t == "number":
        return schema.get("minimum", 0.5)
    if t == "boolean":
        return True
    return "text"


def path_value(route: str, param: str, w: World) -> str:
    if param == "template_id":
        if "use-case" in route:
            return "churn"
        return w.ids["pipe_template_id" if "pipeline-templates" in route else "exp_template_id"]
    if param == "model_id" and "describe" in route:
        return "lr"
    if param == "export_format":
        return "joblib"
    if param == "kind":
        return "auc" if "trials" in route or "runs" in route else "histogram"
    if param in ("course_id",):
        return "foundations"
    return w.ids.get(param) or {"module": "m", "step": "s", "code": "MLF-AAAA-BBBB"}.get(
        param, UNKNOWN
    )


def fill(route: str, w: World, ids: dict[str, str] | None = None) -> str:
    def sub(m: re.Match) -> str:
        if ids is not None and ids.get(m[1]):
            return ids[m[1]]
        return path_value(route, m[1], w)

    return re.sub(r"\{(\w+)\}", sub, route)


# ----------------------------------------------------------------------- fuzz


def frame_of(e: BaseException) -> str:
    """Innermost frame in our own code, as ``file:func:line``."""
    for f in reversed(traceback.extract_tb(e.__traceback__)):
        fn = f.filename.replace("\\", "/")
        if "site-packages" not in fn and ("pycaret_server/" in fn or "/engine/pycaret/" in fn):
            return f"{fn.split('pycaret_server/')[-1].split('/engine/')[-1]}:{f.name}:{f.lineno}"
    return "?"


class Fuzzer:
    def __init__(self, w: World, out: Path) -> None:
        self.w, self.out, self.n = w, out, 0
        self.stats: collections.Counter = collections.Counter()

    def emit(self, kind: str, op: str, case: str, **kw: Any) -> None:
        self.stats[kind] += 1
        with self.out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"kind": kind, "op": op, "case": case, **kw}, default=str) + "\n")

    def call(self, op: str, case: str, method: str, url: str, who: str, **kw: Any) -> Any:
        w = self.w
        w.exc.clear()
        t0 = time.time()
        headers = {**w.h.get(who, {}), **kw.pop("headers", {})}
        try:
            r = w.client.request(method, url, headers=headers, **kw)
        except Exception as e:  # noqa: BLE001 - httpx refused to build the request
            self.stats["client-refused"] += 1
            _ = e
            return None
        dt = time.time() - t0
        self.n += 1
        self.stats[f"status {r.status_code // 100}xx"] += 1
        if w.exc or r.status_code >= 500:
            e = w.exc[-1] if w.exc else None
            if e is None:
                body = self._json(r)
                detail = body.get("detail") if isinstance(body, dict) else None
                if isinstance(body, dict) and (
                    body.get("code") not in (None, "unexpected_server_error")
                    or (isinstance(detail, dict) and detail.get("code"))
                ):
                    self.stats[f"coded {r.status_code}"] += 1
                    return r  # an upstream that is off or not configured
            self.emit(
                "500", op, case, status=r.status_code, exc=type(e).__name__ if e else "", msg=str(e)[:200],
                frame=frame_of(e) if e else "", body=r.text[:200],
            )  # fmt: skip
        elif "Traceback (most recent" in r.text or re.search(r'File "[^"]+", line \d+', r.text):
            self.emit("traceback", op, case, status=r.status_code, body=r.text[:300])
        elif 400 <= r.status_code < 500:
            body = self._json(r)
            d = body.get("detail") if isinstance(body, dict) else None
            if isinstance(body, dict) and not body.get("code") and not isinstance(d, list):
                if not (isinstance(d, dict) and d.get("code")) and d not in (
                    "Not Found",
                    "Method Not Allowed",
                ):
                    self.emit("uncoded", op, case, status=r.status_code, body=r.text[:200])
            elif isinstance(body, dict) and body.get("code") in ("bad_request", "invalid_request"):
                self.emit("generic-code", op, case, status=r.status_code, body=r.text[:240])
            elif isinstance(d, list):
                self.stats["validation-list"] += 1
                if not body.get("code"):
                    self.stats["validation-list-uncoded"] += 1
        if dt > SLOW_S:
            self.emit("slow", op, case, secs=round(dt, 1), status=r.status_code)
        return r

    @staticmethod
    def _json(r: Any) -> Any:
        try:
            return r.json()
        except Exception:  # noqa: BLE001
            return {}

    def who(self, route: str) -> str:
        if "/academy/" in route:
            return "learner"
        if route.startswith("/admin"):
            return "root"
        return "alice"

    def op(self, route: str, method: str, op: dict, comps: dict, limit: int) -> None:
        w, name = self.w, f"{method} {route}"
        w.restore()
        who = self.who(route)
        url = "/api/v1" + fill(route, w)
        params = [p["name"] for p in op.get("parameters", []) if p["in"] == "query"]
        destructive = method == "DELETE"
        body = self.baseline(name, op, comps)
        kw: dict[str, Any] = {"json": body} if isinstance(body, dict) else {}
        cases = 0
        # bad ids
        path_params = re.findall(r"\{(\w+)\}", route)
        for pp in path_params:
            for bad in BAD_ID:
                u = "/api/v1" + fill(route, w, {pp: bad})
                self.call(name, f"path {pp}={bad[:12]}", method, u, who, **kw)
        # other tenant / no auth / viewer
        self.call(name, "anon", method, url, "nobody", **kw)
        self.call(
            name,
            "badtoken",
            method,
            url,
            "x",
            headers={"Authorization": "Bearer é.x.y".encode("latin-1").decode("latin-1")},
            **kw,
        )
        if path_params and "/academy/" not in route and route not in self.PUBLIC:
            r = self.call(name, "other-tenant", method, url, "bob", **kw)
            if r is not None and r.status_code < 400 and r.text not in ("[]", "{}"):
                self.emit("LEAK", name, "other-tenant", status=r.status_code, body=r.text[:200])
            if method != "GET":
                r = self.call(name, "viewer", method, url, "vic", **kw)
                if r is not None and r.status_code < 400:
                    self.emit(
                        "viewer-write", name, "viewer", status=r.status_code, body=r.text[:200]
                    )
            w.restore()
        # ids of another tenant in the path (one at a time) and in the body
        for pp in path_params:
            if w.b.get(pp) and len(path_params) > 1:
                r = self.call(
                    name,
                    f"mixed path {pp}",
                    method,
                    "/api/v1" + fill(route, w, {pp: w.b[pp]}),
                    who,
                    **kw,
                )
                if r is not None and r.status_code < 400:
                    self.emit(
                        "LEAK", name, f"mixed path {pp}", status=r.status_code, body=r.text[:200]
                    )
        if isinstance(body, dict):
            for k in list(body):
                other = w.b.get(k) or (w.b["data_source_id"] if k == "target_id" else None)
                if other and not destructive:
                    r = self.call(name, f"foreign {k}", method, url, who, json={**body, k: other})
                    if r is not None and r.status_code < 400:
                        self.emit(
                            "foreign-id",
                            name,
                            f"foreign {k}",
                            status=r.status_code,
                            body=r.text[:200],
                        )
                    w.restore()
        # query
        for q in params:
            for bad in BAD_QUERY:
                self.call(name, f"query {q}={bad[:10]!r}", method, url, who, params={q: bad}, **kw)
        if params:
            base = {q: QUERY[q] for q in params if q in QUERY}
            self.call(name, "query base", method, url, who, params=base, **kw)
        # body
        if isinstance(body, dict):
            J = {"content-type": "application/json"}
            for tag, raw in (("bad-json", b"{"), ("empty", b""), ("null", b"null"), ("list", b"[]"), ("str", b'"x"'),
                             ("num", b"1"), ("binary", b"\xff\xfe\x00"), ("deep", b"[" * 5000), ("nan", b"NaN"),
                             ("surr", b'{"name": "\\ud800"}'), ("obj", b"{}"), ("dupkey", b'{"name":"a","name":1}')):  # fmt: skip
                self.call(name, f"raw {tag}", method, url, who, content=raw, headers=J)
            self.call(
                name,
                "wrong content-type",
                method,
                url,
                who,
                content=b"a=b",
                headers={"content-type": "text/plain"},
            )
            if not destructive:
                self.mutations(name, method, url, who, body, limit - cases)
                r1 = self.call(name, "valid", method, url, who, json=body)
                self.call(name, "repeat", method, url, who, json=body)
                _ = r1
        elif not destructive:
            self.call(name, "plain", method, url, who)
            self.call(name, "plain-repeat", method, url, who)
        else:
            self.call(name, "delete", method, url, who)
            self.call(name, "delete-again", method, url, who)
            for m2 in ("GET", "PATCH"):
                self.call(
                    name,
                    f"after-delete {m2}",
                    m2,
                    url,
                    who,
                    **({"json": {}} if m2 == "PATCH" else {}),
                )

    PUBLIC = {
        "/academy/certificates/{code}", "/use-case-templates", "/describe/models/{model_id}",
    }  # fmt: skip

    def baseline(self, name: str, op: dict, comps: dict) -> Any:
        short = name.replace(" /api/v1", " ")
        if short in UNTYPED:
            return resolve(UNTYPED[short], self.w)
        content = op.get("requestBody", {}).get("content", {})
        if "application/json" in content:
            got = example(content["application/json"]["schema"], comps, "_", self.w)
            return got if isinstance(got, dict) else {}
        return None

    def mutations(self, name: str, method: str, url: str, who: str, body: dict, limit: int) -> None:
        n = 0
        for k in list(body):
            rest = {x: v for x, v in body.items() if x != k}
            todo = [("missing", rest)] + [(t, {**body, k: v}) for t, v in BAD]
            if isinstance(body[k], dict) and body[k]:
                for k2 in body[k]:
                    todo += [(f".{k2} {t}", {**body, k: {**body[k], k2: v}}) for t, v in BAD]
            if isinstance(body[k], list) and body[k] and isinstance(body[k][0], dict):
                for k2 in body[k][0]:
                    todo += [
                        (f"[0].{k2} {t}", {**body, k: [{**body[k][0], k2: v}]}) for t, v in BAD
                    ]
                todo += [("x200 ", {**body, k: body[k] * 200})]
            for tag, b in todo:
                if n >= limit:
                    return
                n += 1
                try:
                    raw = json.dumps(b).encode("ascii")
                except (ValueError, TypeError):
                    continue
                self.call(name, f"{k}{'' if tag.startswith(('.', '[')) else ' '}{tag}", method, url, who,
                          content=raw, headers={"content-type": "application/json"})  # fmt: skip
        self.call(
            name,
            "extra field",
            method,
            url,
            who,
            json={**body, "zzz": 1, "id": UNKNOWN, "workspace_id": self.w.b["workspace_id"]},
        )


def uploads(fz: Fuzzer) -> None:
    """Careless files on every upload route."""
    import zipfile

    w = fz.w
    ws = w.ids["workspace_id"]

    def xlsx(members: dict[str, bytes]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for k, v in members.items():
                z.writestr(k, v)
        return buf.getvalue()

    wide = ",".join(f"c{i}" for i in range(3000)) + "\n" + ",".join("1" for _ in range(3000)) + "\n"
    files: dict[str, bytes] = {
        "empty": b"", "bom only": b"\xef\xbb\xbf", "newline": b"\n\n\n", "binary": os.urandom(4000),
        "nul": b"a,b\n1,\x002\n", "png": b"\x89PNG\r\n\x1a\n" + os.urandom(500), "header only": b"a,b\n",
        "one col": b"a\n1\n2\n", "one cell": b"a", "dup headers": b"a,a,b\n1,2,3\n4,5,6\n",
        "empty headers": b",,\n1,2,3\n", "ragged": b"a,b\n1,2,3\n4\n5,6,7,8\n", "unclosed quote": b'a,b\n"1,2\n3,4\n',
        "latin1": "año,niño\ncañón,é\n".encode("latin-1"), "utf16": "a,b\n1,2\n".encode("utf-16"),
        "utf8 bom": "﻿a,b\n1,2\n".encode(), "cp1252 quotes": b"a,b\n\x93x\x94,2\n", "semicolon": b"a;b\n1;2,5\n",
        "tab": b"a\tb\n1\t2\n", "mixed": b"a,b\n1,x\ny,2\n,\n", "inf": b"a,b\ninf,1e999\n-inf,nan\n",
        "long cell": b"a,b\n" + b"z" * 200_000 + b",1\n", "wide": wide.encode(), "long header": b"h" * 5000 + b",b\n1,2\n",
        "emoji": "😀,b\n1,2\n".encode(), "formula": b"a,b\n=cmd|' /C calc'!A0,1\n", "cr only": b"a,b\r1,2\r3,4\r",
        "json": b'[{"a":1},{"a":2,"b":"x"}]', "json obj": b'{"a":1}', "json empty": b"[]", "json nested": b'[{"a":{"b":[1,2]}}]',
        "json deep": b"[" * 3000, "json nan": b'[{"a":NaN}]', "json scalars": b"[1,2,3]", "json surr": b'[{"a":"\\ud800"}]',
        "parquet trunc": b"PAR1" + b"\x00" * 40 + b"PAR1", "zip": xlsx({"a.txt": b"x"}), "zip bomb": xlsx({"xl/worksheets/sheet1.xml": b"0" * 30_000_000}),
        "html": b"<html><table><tr><td>1</td></tr></table></html>", "nul header": b"a\x00b,c\n1,2\n",
    }  # fmt: skip
    try:
        import pandas as pd

        b = io.BytesIO()
        pd.DataFrame({"a": [1, 2], "b": ["x", None]}).to_excel(b, index=False)
        files["xlsx ok"] = b.getvalue()
        b = io.BytesIO()
        pd.DataFrame({"a": []}).to_excel(b, index=False)
        files["xlsx empty"] = b.getvalue()
        b = io.BytesIO()
        pd.DataFrame({"a": [1, 2]}).to_parquet(b)
        files["parquet ok"] = b.getvalue()
    except Exception as e:  # noqa: BLE001
        print("excel/parquet writers unavailable:", e)
    made: list[tuple[str, str]] = []
    for route in ("upload", "inspect-excel", "upload-excel", "upload-parquet", "upload-json"):
        w.restore()
        for tag, raw in files.items():
            fn = {"upload": "f.csv", "upload-json": "f.json", "upload-parquet": "f.parquet"}.get(
                route, "f.xlsx"
            )
            r = fz.call(f"POST upload {route}", f"file {tag}", "POST", f"/api/v1/workspaces/{ws}/data-sources/{route}", "alice",
                        data={"name": f"{route} {tag}"}, files={"file": (fn, raw, "application/octet-stream")})  # fmt: skip
            if r is not None and r.status_code < 300 and route.startswith("upload"):
                did = fz._json(r).get("id")
                made.append((f"{route} {tag}", did))
                for sub in (
                    "",
                    "/profile",
                    "/profile?target_column=a",
                    "/datasets",
                    "/usage",
                    "/recommendations",
                ):
                    fz.call(
                        f"GET after {route} {sub}",
                        f"file {tag}",
                        "GET",
                        f"/api/v1/data-sources/{did}{sub}",
                        "alice",
                    )
        for tag, fn in (
            ("no ext", "f"),
            ("long name", "n" * 400 + ".csv"),
            ("traverse", "../../x.csv"),
            ("nul", "a\x00.csv"),
            ("emoji", "😀.csv"),
            ("exe", "x.exe"),
        ):
            fz.call(f"POST upload {route}", f"filename {tag}", "POST", f"/api/v1/workspaces/{ws}/data-sources/{route}", "alice",
                    data={"name": f"fn {tag}"}, files={"file": (fn, b"a,b\n1,2\n", "text/csv")})  # fmt: skip
        for tag, nm in (
            ("empty", ""),
            ("space", "  "),
            ("300", "n" * 300),
            ("nul", "a\x00b"),
            ("emoji", "😀"),
            ("dup", "churn"),
        ):
            fz.call(f"POST upload {route}", f"name {tag}", "POST", f"/api/v1/workspaces/{ws}/data-sources/{route}", "alice",
                    data={"name": nm}, files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")})  # fmt: skip
        fz.call(
            f"POST upload {route}",
            "file not a file",
            "POST",
            f"/api/v1/workspaces/{ws}/data-sources/{route}",
            "alice",
            data={"name": "q", "file": "x"},
        )
    w.restore()
    batch_files = {**files, "missing col": b"a,b\n1,2\n", "extra col": b"a,b,c,zz\n1,2,x,9\n", "reordered": b"c,b,a\nx,2,1\n",
                   "mistyped": b"a,b,c\nhello,2,x\n", "dup col": b"a,a,b,c\n1,1,2,x\n"}  # fmt: skip
    for tag, raw in batch_files.items():
        ext = (
            ".json"
            if tag.startswith("json")
            else ".xlsx"
            if "xlsx" in tag or "zip" in tag
            else ".parquet"
            if "parquet" in tag
            else ".csv"
        )
        r = fz.call("POST batch", f"file {tag}", "POST", f"/api/v1/deployments/{w.ids['deployment_id']}/batch", "alice",
                    files={"file": ("b" + ext, raw, "application/octet-stream")})  # fmt: skip
        if r is not None and r.status_code < 300:
            bid = fz._json(r).get("id")
            for _ in range(60):
                j = fz._json(fz.call("GET batch", tag, "GET", f"/api/v1/batch-jobs/{bid}", "alice"))
                if j.get("status") not in ("queued", "running", "pending"):
                    break
                time.sleep(0.2)
            ed = j.get("error_details") or {}
            if j.get("status") == "failed" and not ed.get("code"):
                fz.emit(
                    "uncoded",
                    "batch job",
                    f"file {tag}",
                    body=json.dumps({k: j.get(k) for k in ("error", "error_details")})[:400],
                )
            elif j.get("status") not in ("succeeded", "failed"):
                fz.emit("slow", "batch job", f"file {tag}", body=str(j.get("status")))
            fz.call("GET batch dl", tag, "GET", f"/api/v1/batch-jobs/{bid}/download", "alice")


def concurrency(fz: Fuzzer) -> None:
    """The same create sent by several threads at once (double click)."""
    from concurrent.futures import ThreadPoolExecutor

    w = fz.w
    ws, pid = w.ids["workspace_id"], w.ids["project_id"]
    jobs = [
        ("POST", f"/workspaces/{ws}/projects", {"name": "dup"}),
        ("POST", f"/projects/{pid}/experiments", {"name": "dup", "task": "classification", "target": "y"}),
        ("POST", f"/workspaces/{ws}/registered-models", {"name": "dup"}),
        ("POST", f"/workspaces/{ws}/secrets", {"name": "dup", "value": "v"}),
        ("POST", f"/workspaces/{ws}/connections", {"name": "dup", "kind": "http", "config": {}}),
        ("POST", f"/workspaces/{ws}/data-sources", {"name": "dup", "kind": "http", "config": {}}),
        ("POST", f"/pipelines/{w.ids['pipeline_id']}/deployments", {"name": "dup", "endpoint_slug": "dupdup"}),
        ("POST", f"/runs/{w.ids['run_id']}/trials/{w.ids['trial_id']}/promote", {"name": "dup"}),
        ("POST", f"/workspaces/{ws}/experiment-templates", {"name": "dup", "task": "classification", "setup_params": {}}),
        ("POST", f"/workspaces/{ws}/pipeline-templates", {"name": "dup", "task": "classification", "steps": []}),
        ("POST", f"/projects/{pid}/notebooks", {"name": "dup"}),
        ("POST", f"/projects/{pid}/analyses", {"name": "dup", "kind": "anova_oneway"}),
        ("POST", f"/pipeline-specs/{w.ids['spec_id']}/recommendation-dismissals", {"rule": "dup"}),
        ("PATCH", f"/pipeline-specs/{w.ids['spec_id']}", {"name": "v"}),
        ("PUT", f"/deployments/{w.ids['deployment_id']}/drift-settings", {"enabled": True, "interval_seconds": 3600}),
        ("PUT", f"/workspaces/{ws}/llm/settings", {"provider": "fake", "model_name": "f", "enabled": True}),
        ("POST", "/auth/signup", {"email": "dup@example.com", "password": "longenough123", "accept_terms": True}),
        ("POST", f"/workspaces/{ws}/members", {"email": "bob@example.com", "role": "viewer"}),
    ]  # fmt: skip
    for method, url, body in jobs:
        w.restore()
        with ThreadPoolExecutor(6) as ex:
            rs = list(
                ex.map(
                    lambda _, method=method, url=url, body=body: w.client.request(
                        method, "/api/v1" + url, json=body, headers=w.h["alice"]
                    ),
                    range(6),
                )
            )
        codes = sorted(r.status_code for r in rs)
        fz.n += 6
        for r in rs:
            if r.status_code >= 500:
                e = w.exc[-1] if w.exc else None
                fz.emit("500", f"{method} {url}".replace(ws, "{ws}").replace(pid, "{pid}"), "concurrent", status=r.status_code,
                        exc=type(e).__name__, msg=str(e)[:200], frame=frame_of(e) if e else "", body=r.text[:100])  # fmt: skip
                break
        print("concurrent", method, re.sub(r"[0-9a-f-]{36}", "{id}", url), codes, flush=True)


def summary(path: Path) -> None:
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    print(collections.Counter(r["kind"] for r in rows))
    groups: dict[tuple, list] = collections.defaultdict(list)
    for r in rows:
        if r["kind"] == "500":
            key = (
                r["kind"],
                r.get("frame"),
                r.get("exc"),
                re.sub(r"\d+", "N", r.get("msg", ""))[:70],
            )
        elif r["kind"] in ("uncoded", "generic-code"):
            key = (
                r["kind"],
                r["op"],
                "",
                re.sub(r"[0-9a-f-]{36}|\d+", "N", str(r.get("body")))[:90],
            )
        else:
            key = (r["kind"], r["op"], "", "")
        groups[key].append(r)
    for key, rs in sorted(groups.items(), key=lambda kv: (kv[0][0], -len(kv[1]))):
        ops = sorted({r["op"] for r in rs})
        print(f"{len(rs):4d} {key[0]:12s} {key[1]} | {key[2]} | {key[3]}")
        print(
            f"       ops={ops[:4]}{'...' if len(ops) > 4 else ''} cases={sorted({r['case'] for r in rs})[:6]}"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="fuzz.jsonl")
    ap.add_argument("--only", default="")
    ap.add_argument("--start", default="", help="skip routes before the first one matching")
    ap.add_argument("--max-per-route", type=int, default=400)
    ap.add_argument("--no-uploads", action="store_true")
    ap.add_argument("--summary")
    a = ap.parse_args()
    if a.summary:
        return summary(Path(a.summary))
    logging.disable(logging.CRITICAL)
    install_no_network()
    import pycaret_server

    print("api:", pycaret_server.__file__, flush=True)
    try:
        w = World()
    except BaseException:  # noqa: BLE001 - pools may keep the interpreter alive
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    from pycaret_server.runs import dispatch

    real = dispatch._enqueue_or_submit
    # No training while fuzzing.
    from pycaret_server.runs.orchestrator import RunOrchestrator

    dispatch._enqueue_or_submit = lambda jobs, settings: None
    real_submit = {
        n: getattr(RunOrchestrator, n) for n in dir(RunOrchestrator) if n.startswith("submit")
    }
    for n in real_submit:
        setattr(RunOrchestrator, n, lambda *a, **k: None)
    fz = Fuzzer(w, Path(a.out))
    spec = w.app.openapi()
    comps = spec["components"]["schemas"]
    skip = {"POST /admin/restore", "POST /auth/demo"}
    t0 = time.time()
    started = not a.start
    for route, methods in spec["paths"].items():
        for method, op in methods.items():
            name = f"{method.upper()} {route}"
            short = route.replace("/api/v1", "")
            if a.only and a.only not in name or f"{method.upper()} {short}" in skip:
                continue
            started = started or a.start in name
            if not started or not route.startswith("/api/v1"):
                continue
            t = time.time()
            try:
                fz.op(short, method.upper(), op, comps, a.max_per_route)
            except Exception:  # noqa: BLE001
                print("HARNESS", name, traceback.format_exc()[-600:], flush=True)
            print(f"{time.time() - t0:6.0f}s {time.time() - t:5.1f}s n={fz.n} {name}", flush=True)
    dispatch._enqueue_or_submit = real
    for n, fn in real_submit.items():
        setattr(RunOrchestrator, n, fn)
    if not a.no_uploads and not a.only:
        uploads(fz)
        concurrency(fz)
    print(json.dumps({"requests": fz.n, **fz.stats}))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
