"""What starts a pipeline: schedule, new data, drift alert, webhook, git push.

Every trigger funnels through :func:`fire`, which applies the same rules (trigger and pipeline
enabled, a de-bounce window so an alert storm starts one run, the workspace's daily run
quota) and records the outcome on the trigger. The schedule trigger is a ``ScheduledJob`` of
kind ``pipedag_run`` so it rides on the existing scheduler (and its leader lock).

Inbound webhooks (``POST /orchestration/hooks/{trigger_id}``) authenticate with the trigger's
own secret, not a user: a generic token header, GitHub's ``X-Hub-Signature-256`` HMAC, GitLab's
``X-Gitlab-Token`` or Gitea's ``X-Gitea-Signature``. Every failure answers the same 401.
"""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import json
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import DataSource, Deployment, GitRepository, ScheduledJob, get_session
from pycaret_server.errors import ApiError
from pycaret_server.pipedag import engine
from pycaret_server.pipedag import service as svc
from pycaret_server.pipedag.models import PipedagPipeline, PipedagTrigger

_log = logging.getLogger(__name__)

KINDS = ("schedule", "data_arrival", "drift_alert", "webhook", "git_push", "monitor_alert", "slo_breach")
SECRET_KINDS = ("webhook", "git_push")
MAX_HOOK_BODY = 1_000_000
MAX_BRANCHES = 20
MAX_PATHS = 50
MAX_PARAM_BYTES = 8_000


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _invalid(detail: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "pipeline_trigger_invalid",
        f"the trigger is not valid: {detail}",
        detail=detail,
    )


# -------------------------------------------------------------- definitions


def _text_list(value: Any, what: str, cap: int) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise _invalid(f"{what} must be a list of text")
    if len(value) > cap:
        raise _invalid(f"{what} has too many entries (at most {cap})")
    return [x.strip()[:200] for x in value]


def normalize_config(db: Session, workspace_id: str, kind: str, config: Any) -> dict[str, Any]:
    """Validated, canonical config of a trigger (raises 422 ``pipeline_trigger_invalid``)."""
    if kind not in KINDS:
        raise _invalid(f"unknown kind {kind!r}")
    cfg = dict(config or {})
    if not isinstance(config or {}, dict):
        raise _invalid("config must be an object")
    if kind == "schedule":
        from apscheduler.triggers.cron import CronTrigger

        from pycaret_server.billing.account_limits import check_schedule

        if cfg.get("interval_seconds") is not None:
            iv = cfg["interval_seconds"]
            if isinstance(iv, bool) or not isinstance(iv, int) or iv < 1 or iv > 366 * 86400:
                raise _invalid("interval_seconds must be a whole number of seconds")
            out: dict[str, Any] = {"interval_seconds": iv}
        elif cfg.get("cron"):
            try:
                CronTrigger.from_crontab(str(cfg["cron"]), timezone="UTC")
            except (ValueError, TypeError):
                raise _invalid("cron is not a valid 5-field expression") from None
            out = {"cron": str(cfg["cron"]).strip()}
        else:
            raise _invalid("a schedule needs cron or interval_seconds")
        check_schedule(db, workspace_id, out)
        return out
    if kind == "data_arrival":
        ds_id = cfg.get("data_source_id")
        ds = db.get(DataSource, str(ds_id)) if ds_id else None
        if ds is None or ds.workspace_id != workspace_id:
            raise _invalid("data_source_id must be a data source of this workspace")
        return {"data_source_id": ds.id}
    if kind == "drift_alert":
        dep_id = cfg.get("deployment_id")
        if dep_id:
            dep = db.get(Deployment, str(dep_id))
            if dep is None or dep.workspace_id != workspace_id:
                raise _invalid("deployment_id must be a deployment of this workspace")
            return {"deployment_id": dep.id}
        return {"deployment_id": None}
    if kind in ("monitor_alert", "slo_breach"):
        # ops-fleet: "on breach run this pipeline". Optional deployment; a monitor trigger can also
        # name one alert rule of that deployment.
        dep_id = cfg.get("deployment_id")
        if dep_id:
            dep = db.get(Deployment, str(dep_id))
            if dep is None or dep.workspace_id != workspace_id:
                raise _invalid("deployment_id must be a deployment of this workspace")
        out = {"deployment_id": str(dep_id) if dep_id else None}
        if kind == "monitor_alert":
            rule = cfg.get("rule_id")
            if rule is not None and (not isinstance(rule, str) or len(rule) > 64):
                raise _invalid("rule_id must be the id of an alert rule")
            out["rule_id"] = rule or None
        return out
    if kind == "webhook":
        return {"accept_params": bool(cfg.get("accept_params", False))}
    repo_id = cfg.get("repo_id")
    repo = db.get(GitRepository, str(repo_id)) if repo_id else None
    if repo is None or repo.workspace_id != workspace_id:
        raise _invalid("repo_id must be a git repository of this workspace")
    branches = _text_list(cfg.get("branches"), "branches", MAX_BRANCHES) or [repo.default_branch or "main"]
    return {
        "repo_id": repo.id,
        "provider": repo.provider,
        "branches": branches,
        "paths": _text_list(cfg.get("paths"), "paths", MAX_PATHS),
    }


def new_secret() -> str:
    return "pdt_" + secrets.token_urlsafe(32)


def _store_secret(row: PipedagTrigger, token: str) -> None:
    from pycaret_server.crypto import encrypt

    row.secret_hash = hashlib.sha256(token.encode("utf8")).hexdigest()
    row.secret_encrypted = encrypt(token)
    row.secret_prefix = token[:8]


def create_trigger(
    db: Session,
    pipeline: PipedagPipeline,
    user_id: str | None,
    body: dict[str, Any],
) -> tuple[PipedagTrigger, str | None]:
    """Create a trigger; the secret (webhook / git push) is returned once, never stored in clear."""
    kind = str(body.get("kind") or "")
    svc.check_trigger_quota(db, pipeline.workspace_id)
    if kind in ("monitor_alert", "slo_breach"):
        from pycaret_server.ops_fleet.limits import check_workflow_quota

        check_workflow_quota(db, pipeline.workspace_id)
    cfg = normalize_config(db, pipeline.workspace_id, kind, body.get("config"))
    params = body.get("params") or {}
    if not isinstance(params, dict) or len(json.dumps(params, default=str)) > MAX_PARAM_BYTES:
        raise _invalid("params must be a small object")
    interval = body.get("min_interval_seconds", 60)
    if isinstance(interval, bool) or not isinstance(interval, int) or not 0 <= interval <= 86400:
        raise _invalid("min_interval_seconds must be between 0 and 86400")
    row = PipedagTrigger(
        workspace_id=pipeline.workspace_id,
        pipeline_id=pipeline.id,
        kind=kind,
        config=cfg,
        params=params,
        enabled=bool(body.get("enabled", True)),
        min_interval_seconds=interval,
        created_by=user_id,
    )
    token = None
    if kind in SECRET_KINDS:
        token = new_secret()
        _store_secret(row, token)
    db.add(row)
    db.flush()
    if kind == "schedule":
        job = ScheduledJob(
            workspace_id=pipeline.workspace_id,
            kind="pipedag_run",
            target_id=pipeline.id,
            schedule=cfg,
            spec={"trigger_id": row.id},
            enabled=row.enabled,
            created_by=user_id,
        )
        db.add(job)
        db.flush()
        row.scheduled_job_id = job.id
    db.commit()
    db.refresh(row)
    if kind == "schedule":
        _sync_job(db, row)
    return row, token


def _sync_job(db: Session, row: PipedagTrigger) -> None:
    if not row.scheduled_job_id:
        return
    from pycaret_server.scheduler import schedule_job, unschedule_job

    job = db.get(ScheduledJob, row.scheduled_job_id)
    if job is None:
        return
    job.enabled = bool(row.enabled)
    job.schedule = dict(row.config)
    db.commit()
    try:
        if job.enabled:
            schedule_job(job)
        else:
            unschedule_job(job.id)
    except Exception:  # noqa: BLE001 - the row is saved; the scheduler hydrates it at the next start
        _log.warning("could not (un)schedule trigger %s", row.id, exc_info=True)


def update_trigger(db: Session, row: PipedagTrigger, body: dict[str, Any]) -> PipedagTrigger:
    if "config" in body:
        row.config = normalize_config(db, row.workspace_id, row.kind, body["config"])
    if "enabled" in body:
        row.enabled = bool(body["enabled"])
    if "params" in body:
        if not isinstance(body["params"], dict) or len(json.dumps(body["params"], default=str)) > MAX_PARAM_BYTES:
            raise _invalid("params must be a small object")
        row.params = body["params"]
    if "min_interval_seconds" in body:
        iv = body["min_interval_seconds"]
        if isinstance(iv, bool) or not isinstance(iv, int) or not 0 <= iv <= 86400:
            raise _invalid("min_interval_seconds must be between 0 and 86400")
        row.min_interval_seconds = iv
    db.commit()
    if row.kind == "schedule":
        _sync_job(db, row)
    db.refresh(row)
    return row


def delete_trigger(db: Session, row: PipedagTrigger) -> None:
    job_id = row.scheduled_job_id
    db.delete(row)
    if job_id:
        job = db.get(ScheduledJob, job_id)
        if job is not None:
            db.delete(job)
    db.commit()
    if job_id:
        from pycaret_server.scheduler import unschedule_job

        try:
            unschedule_job(job_id)
        except Exception:  # noqa: BLE001
            _log.debug("unschedule failed", exc_info=True)


def rotate_secret(db: Session, row: PipedagTrigger) -> str:
    token = new_secret()
    _store_secret(row, token)
    db.commit()
    return token


def trigger_json(row: PipedagTrigger) -> dict[str, Any]:
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "pipeline_id": row.pipeline_id,
        "kind": row.kind,
        "config": row.config,
        "params": row.params or {},
        "enabled": row.enabled,
        "min_interval_seconds": row.min_interval_seconds,
        "secret_prefix": row.secret_prefix,
        "hook_path": f"/api/v1/orchestration/hooks/{row.id}" if row.kind in SECRET_KINDS else None,
        "last_fired_at": svc.iso(row.last_fired_at),
        "last_status": row.last_status,
        "last_run_id": row.last_run_id,
        "last_error": row.last_error,
        "created_at": svc.iso(row.created_at),
    }


# ------------------------------------------------------------------- firing


def fire(
    db: Session,
    row: PipedagTrigger,
    *,
    ref: str | None = None,
    extra_params: dict[str, Any] | None = None,
    user_id: str | None = None,
    start: bool = True,
) -> dict[str, Any]:
    """Start a run for ``row`` unless a rule says no; the outcome is stored on the trigger.

    Returns ``{"status": "started"|"disabled"|"debounced"|"limited"|"failed", "run_id"?}``.
    """
    now = _now()

    def done(state: str, **extra: Any) -> dict[str, Any]:
        row.last_status = state
        row.last_error = (extra.get("error") or None) and str(extra["error"])[:300]
        if state in ("started", "failed"):
            row.last_fired_at = now
        if extra.get("run_id"):
            row.last_run_id = extra["run_id"]
        db.commit()
        return {"status": state, **{k: v for k, v in extra.items() if k != "error"}}

    pipeline = db.get(PipedagPipeline, row.pipeline_id)
    if pipeline is None or not row.enabled or not pipeline.enabled:
        return done("disabled")
    last = _aware(row.last_fired_at)
    if last is not None and (now - last) < timedelta(seconds=row.min_interval_seconds):
        return done("debounced")
    try:
        svc.check_run_quota(db, row.workspace_id)
    except ApiError:
        return done("limited", error="daily run limit reached")
    try:
        version = svc.get_version(db, pipeline)
        params = {**(row.params or {}), **(extra_params or {})}
        run = svc.create_run(
            db,
            pipeline,
            version,
            params,
            user_id=user_id or row.created_by,
            trigger_kind=row.kind,
            trigger_ref=ref,
            trigger_id=row.id,
            enforce_quota=False,
        )
    except ApiError as exc:
        db.rollback()
        return done("failed", error=str(exc.detail))
    out = done("started", run_id=run.id)
    if start:
        engine.start_run(run.id)
    return out


def run_schedule_tick(job_id: str) -> None:
    """Handler of the ``pipedag_run`` scheduled job (the scheduler calls it on every tick)."""
    with get_session() as db:
        job = db.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        trig = db.get(PipedagTrigger, (job.spec or {}).get("trigger_id") or "")
        if trig is None:
            job.last_status, job.last_error, job.last_run_at = "error", "trigger not found", _now()
            db.commit()
            return
        result = fire(db, trig, ref=f"schedule:{job_id}")
        job.last_run_at = _now()
        job.last_status = {"started": "ok", "debounced": "skipped", "disabled": "skipped"}.get(
            result["status"], "error" if result["status"] == "failed" else "skipped"
        )
        job.last_error = trig.last_error if job.last_status != "ok" else None
        job.last_run_run_id = result.get("run_id") or job.last_run_run_id
        db.commit()


def _matching(db: Session, workspace_id: str, kind: str) -> list[PipedagTrigger]:
    return list(
        db.scalars(
            select(PipedagTrigger).where(
                PipedagTrigger.workspace_id == workspace_id,
                PipedagTrigger.kind == kind,
                PipedagTrigger.enabled.is_(True),
            )
        )
    )


def on_data_arrival(db: Session, data_source: Any) -> list[dict[str, Any]]:
    """A source got new data (not a held version): start the pipelines that watch it."""
    out = []
    for t in _matching(db, data_source.workspace_id, "data_arrival"):
        if (t.config or {}).get("data_source_id") != data_source.id:
            continue
        out.append(
            fire(
                db,
                t,
                ref=f"data_source:{data_source.id}",
                extra_params={"data_source_id": data_source.id},
            )
        )
    return out


def on_drift_alert(db: Session, alert: Any) -> list[dict[str, Any]]:
    """A drift alert opened on a deployment: start the pipelines that react to it."""
    out = []
    for t in _matching(db, alert.workspace_id, "drift_alert"):
        want = (t.config or {}).get("deployment_id")
        if want and want != alert.deployment_id:
            continue
        out.append(
            fire(
                db,
                t,
                ref=f"drift_alert:{alert.id}",
                extra_params={
                    "deployment_id": alert.deployment_id,
                    "drift_alert_id": alert.id,
                    "max_psi": alert.max_psi,
                },
            )
        )
    return out


def on_monitor_alert(db: Session, alert: Any) -> list[dict[str, Any]]:
    """A monitoring v2 alert opened on a deployment: start the pipelines wired to it (ops-fleet)."""
    out = []
    for t in _matching(db, alert.workspace_id, "monitor_alert"):
        cfg = t.config or {}
        if cfg.get("deployment_id") and cfg["deployment_id"] != alert.deployment_id:
            continue
        if cfg.get("rule_id") and cfg["rule_id"] != alert.rule_id:
            continue
        out.append(
            fire(
                db,
                t,
                ref=f"monitor_alert:{alert.id}",
                extra_params={
                    "deployment_id": alert.deployment_id,
                    "monitor_alert_id": alert.id,
                    "alert_metric": alert.metric,
                    "alert_value": alert.last_value,
                },
            )
        )
    return out


def on_slo_breach(db: Session, workspace_id: str, deployment_id: str, observed: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """A deployment's SLO went into breach: start the pipelines wired to it (ops-fleet)."""
    out = []
    for t in _matching(db, workspace_id, "slo_breach"):
        want = (t.config or {}).get("deployment_id")
        if want and want != deployment_id:
            continue
        out.append(
            fire(
                db,
                t,
                ref=f"slo_breach:{deployment_id}",
                extra_params={
                    "deployment_id": deployment_id,
                    "slo_p95_ms": (observed or {}).get("p95_ms"),
                    "slo_error_rate": (observed or {}).get("error_rate"),
                },
            )
        )
    return out


def notify_safely(fn: Any, *args: Any) -> None:
    """Call a trigger hook from another module; a pipeline problem never breaks that module."""
    try:
        with get_session() as db:
            fn(db, *args)
    except Exception:  # noqa: BLE001
        _log.warning("pipeline trigger hook failed", exc_info=True)


# ------------------------------------------------------------ inbound hooks


def _unauthorized() -> ApiError:
    return ApiError(
        status.HTTP_401_UNAUTHORIZED,
        "pipeline_hook_unauthorized",
        "the webhook was not accepted",
    )


def _secret_of(row: PipedagTrigger) -> str | None:
    if not row.secret_encrypted:
        return None
    from pycaret_server.crypto import decrypt

    try:
        return decrypt(row.secret_encrypted)
    except Exception:  # noqa: BLE001
        return None


def _header(headers: dict[str, str], name: str) -> str:
    low = name.lower()
    for k, v in headers.items():
        if k.lower() == low:
            return v
    return ""


def _authenticate(row: PipedagTrigger, headers: dict[str, str], body: bytes) -> str:
    """The provider that vouched for the request (``generic|github|gitlab|gitea``) or 401."""
    secret = _secret_of(row)
    if not secret:
        raise _unauthorized()
    sig = _header(headers, "X-Hub-Signature-256")
    if sig:
        want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, want):
            return "github"
        raise _unauthorized()
    gitea = _header(headers, "X-Gitea-Signature")
    if gitea:
        if hmac.compare_digest(gitea, hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()):
            return "gitea"
        raise _unauthorized()
    token = _header(headers, "X-Gitlab-Token")
    if token:
        if hmac.compare_digest(token, secret):
            return "gitlab"
        raise _unauthorized()
    bearer = _header(headers, "X-Pipeline-Token") or _header(headers, "Authorization").removeprefix("Bearer ").strip()
    if bearer and hmac.compare_digest(hashlib.sha256(bearer.encode()).hexdigest(), row.secret_hash or ""):
        return "generic"
    raise _unauthorized()


def parse_push(provider: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any] | None:
    """Branch, sha, repo, paths and message of a push event (``None`` when it is not a push)."""
    event = _header(headers, "X-GitHub-Event") or _header(headers, "X-Gitlab-Event") or _header(headers, "X-Gitea-Event")
    if event and event.lower() in ("ping", "system hook"):
        return None
    ref = str(payload.get("ref") or "")
    if not ref.startswith("refs/heads/"):
        return None  # a tag push or an event that is not a push
    sha = str(payload.get("after") or payload.get("checkout_sha") or "")
    commits = payload.get("commits") or []
    paths: set[str] = set()
    for c in commits if isinstance(commits, list) else []:
        for key in ("added", "modified", "removed"):
            for pth in c.get(key) or []:
                paths.add(str(pth))
    repo = payload.get("repository") or {}
    pusher = payload.get("pusher") or {}
    message = ""
    if commits and isinstance(commits, list) and isinstance(commits[-1], dict):
        message = str(commits[-1].get("message") or "")
    head = payload.get("head_commit") or {}
    if not message and isinstance(head, dict):
        message = str(head.get("message") or "")
    return {
        "branch": ref.removeprefix("refs/heads/"),
        "sha": sha,
        "deleted": bool(payload.get("deleted")) or set(sha) <= {"0"},
        "repo": str(repo.get("html_url") or repo.get("homepage") or repo.get("clone_url") or repo.get("name") or ""),
        "paths": sorted(paths),
        "pusher": str(pusher.get("name") or payload.get("user_name") or "")[:100],
        "message": message.strip()[:200],
    }


def handle_hook(db: Session, trigger_id: str, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    """Process one inbound delivery for ``trigger_id`` (see the module docstring)."""
    if len(body) > MAX_HOOK_BODY:
        raise _unauthorized()
    row = db.get(PipedagTrigger, trigger_id)
    if row is None or row.kind not in SECRET_KINDS or not row.enabled:
        raise _unauthorized()
    provider = _authenticate(row, headers, body)
    try:
        payload = json.loads(body.decode("utf8")) if body.strip() else {}
    except (ValueError, UnicodeDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    delivery = (
        _header(headers, "X-GitHub-Delivery")
        or _header(headers, "X-Gitea-Delivery")
        or _header(headers, "X-Request-Id")
        or None
    )
    if delivery and row.last_run_id:
        from pycaret_server.pipedag.models import PipedagRun

        seen = db.scalars(
            select(PipedagRun.id).where(
                PipedagRun.trigger_id == row.id, PipedagRun.trigger_ref == f"delivery:{delivery}"[:160]
            )
        ).first()
        if seen:
            return {"status": "ignored", "reason": "duplicate_delivery", "run_id": seen}
    if row.kind == "webhook":
        extra: dict[str, Any] = {}
        if (row.config or {}).get("accept_params") and isinstance(payload.get("params"), dict):
            extra = {
                k: v
                for k, v in payload["params"].items()
                if isinstance(k, str) and isinstance(v, (str, int, float, bool, list, dict))
            }
            if len(json.dumps(extra, default=str)) > MAX_PARAM_BYTES:
                extra = {}
        res = fire(db, row, ref=f"delivery:{delivery}" if delivery else "webhook", extra_params=extra)
        return _hook_result(res)
    push = parse_push(provider, headers, payload)
    if push is None:
        return {"status": "ignored", "reason": "not_a_push"}
    if push["deleted"]:
        return {"status": "ignored", "reason": "branch_deleted"}
    cfg = row.config or {}
    if not any(fnmatch.fnmatchcase(push["branch"], pat) for pat in cfg.get("branches") or ["*"]):
        return {"status": "ignored", "reason": "branch_filtered", "branch": push["branch"]}
    wanted = cfg.get("paths") or []
    if wanted and push["paths"] and not any(_path_match(p, w) for p in push["paths"] for w in wanted):
        return {"status": "ignored", "reason": "paths_filtered"}
    res = fire(
        db,
        row,
        ref=f"delivery:{delivery}" if delivery else f"git:{push['sha'][:12]}",
        extra_params={
            "git_sha": push["sha"],
            "git_branch": push["branch"],
            "git_repo": push["repo"],
            "git_pusher": push["pusher"],
            "git_message": push["message"],
        },
    )
    return _hook_result(res)


def _path_match(path: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(path, pattern) or (pattern.endswith("/") and path.startswith(pattern))


def _hook_result(res: dict[str, Any]) -> dict[str, Any]:
    if res["status"] == "started":
        return {"status": "started", "run_id": res["run_id"]}
    return {"status": "ignored", "reason": res["status"]}
