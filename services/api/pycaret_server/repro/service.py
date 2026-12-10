"""Write the immutable provenance rows, read them back, and run a run again.

Recording never blocks training: every ``record_*`` entry point used by the dispatcher or a
worker is wrapped by the caller in a try/except and logs instead of raising. Rows are written
once; there is no update path (a second write for the same run + scope is refused).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import event, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Dataset,
    Experiment,
    ReproEnvironment,
    ReproRecord,
    Run,
    RunReproduction,
    Trial,
)
from pycaret_server.errors import ApiError
from pycaret_server.repro import compare as cmp
from pycaret_server.repro import fingerprint as fp
from pycaret_server.repro.determinism import determinism_warnings

_log = logging.getLogger(__name__)

#: Frozen once written: no column of a record or an environment may change.
_MUTABLE: dict[type, frozenset[str]] = {ReproRecord: frozenset({"updated_at"}), ReproEnvironment: frozenset({"updated_at"})}


@event.listens_for(Session, "before_flush")
def _refuse_updates(session: Session, _ctx: Any, _instances: Any) -> None:
    """Provenance is evidence: an UPDATE of a record or an environment row is a bug."""
    for obj in list(session.dirty):
        allowed = _MUTABLE.get(type(obj))
        if allowed is None:
            continue
        changed = {a.key for a in sa_inspect(obj).attrs if a.history.has_changes()}
        if changed - allowed:
            raise RuntimeError(
                f"{type(obj).__name__} is immutable (tried to change {sorted(changed - allowed)})"
            )


# ------------------------------------------------------------------ environments

_ENV_CACHE: dict[str, dict[str, Any]] = {}


def current_environment() -> dict[str, Any]:
    """Environment of this process, captured once (a process never changes its installed set)."""
    if "env" not in _ENV_CACHE:
        _ENV_CACHE["env"] = fp.capture_environment()
    return _ENV_CACHE["env"]


def ensure_environment(db: Session, env: dict[str, Any]) -> ReproEnvironment:
    """The stored row of ``env`` (by hash), created when new."""
    row = db.scalar(select(ReproEnvironment).where(ReproEnvironment.env_hash == env["env_hash"]))
    if row is not None:
        return row
    row = ReproEnvironment(
        env_hash=env["env_hash"],
        python_version=env["python_version"],
        platform_name=env.get("platform_name"),
        packages=list(env.get("packages") or []),
        engine_versions=dict(env.get("engine_versions") or {}),
    )
    db.add(row)
    db.flush()
    return row


# ------------------------------------------------------------------ data

_HASH_CACHE: dict[tuple[str, int, int], str] = {}


def hash_upload(path: str | None, workspace_id: str | None, db: Session | None = None) -> str | None:
    """sha256 of an upload the run reads. ``None`` when it cannot be read (never raises)."""
    if not path:
        return None
    try:
        import hashlib

        from pycaret_server.datasources.uploads import local_file, read_upload_bytes

        local = local_file(path)
        if local is not None:
            st = local.stat()
            key = (str(local), st.st_size, st.st_mtime_ns)
            if key not in _HASH_CACHE:
                if len(_HASH_CACHE) > 256:
                    _HASH_CACHE.clear()
                _HASH_CACHE[key] = fp.hash_file(local) or ""
            return _HASH_CACHE[key] or None
        data = read_upload_bytes({"path": path}, workspace_id=workspace_id, db=db)
        return hashlib.sha256(data).hexdigest()
    except Exception:  # noqa: BLE001 - provenance never blocks training
        _log.info("could not hash the data of a run", exc_info=True)
        return None


#: ``(db, data_source_id, data_hash) -> {"dataset_id", "data_version"}`` or ``{}``.
DatasetVersionResolver = Callable[[Session, str, str], dict[str, Any]]
_RESOLVERS: list[DatasetVersionResolver] = []


def register_dataset_version_resolver(fn: DatasetVersionResolver) -> None:
    """Seam for immutable dataset versions (the ``dataval`` branch calls this once at import).

    Registered resolvers are asked first, in order; the first non-empty answer wins. Without any
    (or when none knows the hash) the built-in lookup over ``datasets.content_hash`` answers, and
    when that finds nothing the run keeps its own computed ``data_hash``.
    """
    if fn not in _RESOLVERS:
        _RESOLVERS.append(fn)


def resolve_dataset_version(
    db: Session, data_source_id: str | None, data_hash: str | None
) -> dict[str, Any]:
    """Which stored dataset version holds ``data_hash``: ``{"dataset_id", "data_version"}`` or ``{}``.

    ``{}`` means no version has that hash (an upload is not versioned): the record then keeps
    the hash computed from the bytes, with ``data_hash_source="computed"``.
    """
    if not data_source_id or not data_hash:
        return {}
    for resolver in _RESOLVERS:
        try:
            got = resolver(db, data_source_id, data_hash)
        except Exception:  # noqa: BLE001 - a resolver outage must not stop a run
            _log.warning("dataset version resolver failed", exc_info=True)
            continue
        if got:
            return {"dataset_id": got.get("dataset_id"), "data_version": got.get("data_version")}
    row = db.scalar(
        select(Dataset)
        .where(Dataset.data_source_id == data_source_id, Dataset.content_hash == data_hash)
        .order_by(Dataset.version.desc())
    )
    if row is None:
        return {}
    return {"dataset_id": row.id, "data_version": row.version}


def _data_ref(ds: Any, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Where the rows came from, without secrets: kind, table / query / url, snapshot reference."""
    ref: dict[str, Any] = {}
    if ds is not None:
        cfg = ds.config or {}
        ref["kind"] = ds.kind
        ref["name"] = (ds.name or "")[:120]
        for key in ("table", "query", "sql", "url", "schema", "dataset"):
            val = cfg.get(key)
            if isinstance(val, str) and val:
                ref[key] = val[:2000]
        for key in ("rows", "row_count", "bytes", "size_bytes"):
            if isinstance(cfg.get(key), (int, float)):
                ref[key] = cfg[key]
    elif snapshot.get("sklearn_dataset"):
        ref["kind"] = "sklearn"
        ref["name"] = str(snapshot["sklearn_dataset"])
    elif snapshot.get("data_inline_rows"):
        ref["kind"] = "inline"
        ref["rows"] = snapshot["data_inline_rows"]
    if snapshot.get("data_source_path"):
        ref["snapshot"] = str(snapshot["data_source_path"])
    return ref


# ------------------------------------------------------------------ writing


def _exists(db: Session, run_id: str, scope_key: str) -> bool:
    return (
        db.scalar(
            select(ReproRecord.id).where(
                ReproRecord.run_id == run_id, ReproRecord.scope_key == scope_key
            )
        )
        is not None
    )


def record_run_start(
    db: Session,
    run: Run,
    *,
    workspace_id: str,
    ds: Any = None,
    inline_rows: list[dict[str, Any]] | None = None,
    spec_steps: list[Any] | None = None,
    user_id: str | None = None,
) -> ReproRecord | None:
    """Write the run-level record at dispatch: data, spec, code, seeds, dispatcher environment.

    Idempotent: a run already recorded returns ``None``.
    """
    if _exists(db, run.id, "run"):
        return None
    snap = run.snapshot or {}
    data_hash = None
    source = None
    if snap.get("data_source_path"):
        data_hash = hash_upload(str(snap["data_source_path"]), workspace_id, db)
    elif inline_rows:
        data_hash = fp.hash_rows(inline_rows)
    elif snap.get("sklearn_dataset"):
        data_hash = fp.hash_json({"sklearn_dataset": snap["sklearn_dataset"]})
    version = resolve_dataset_version(db, snap.get("data_source_id"), data_hash)
    if data_hash:
        source = "dataset_version" if version else "computed"
    env = current_environment()
    env_row = ensure_environment(db, env)
    git = fp.capture_git()
    seeds = fp.extract_seeds(snap)
    hardware = fp.capture_hardware()
    ref = _data_ref(ds, snap)
    spec_hash = fp.hash_json(spec_steps) if spec_steps else None
    rec = ReproRecord(
        workspace_id=workspace_id,
        run_id=run.id,
        trial_id=None,
        scope="run",
        scope_key="run",
        origin="server",
        data_hash=data_hash,
        data_hash_source=source,
        data_version=version.get("data_version"),
        dataset_id=version.get("dataset_id"),
        data_source_id=snap.get("data_source_id"),
        data_ref=ref,
        pipeline_spec_id=run.pipeline_spec_id,
        pipeline_spec_version=run.pipeline_spec_version,
        spec_hash=spec_hash,
        git_commit=git["git_commit"],
        git_dirty=git["git_dirty"],
        git_repo=git["git_repo"],
        environment_id=env_row.id,
        image_digest=env.get("image_digest"),
        seeds=seeds,
        hardware=hardware,
        warnings=determinism_warnings(
            snap,
            seeds=seeds,
            hardware=hardware,
            data_ref=ref,
            git=git,
            image_digest=env.get("image_digest"),
            data_hash_known=bool(data_hash) or not (snap.get("data_source_path") or inline_rows),
        ),
        captured_at=datetime.now(UTC),
        created_by=user_id,
    )
    db.add(rec)
    db.commit()
    return rec


def record_trial_start(
    db: Session,
    trial: Trial,
    run: Run,
    *,
    origin: str = "server",
    agent_info: dict[str, Any] | None = None,
) -> ReproRecord | None:
    """Write the trial-level record when a worker starts it: the environment it actually runs in.

    On a compute agent the environment and hardware are what the agent reported when it
    registered; an agent that reported no package list leaves ``environment`` empty (the
    ``env_unknown`` warning says so).
    """
    if _exists(db, run.id, trial.id):
        return None
    snap = run.snapshot or {}
    seeds = fp.extract_seeds(snap)
    env_row = None
    digest = None
    if origin == "agent":
        info = agent_info or {}
        pkgs = sorted(p for p in (info.get("packages") or []) if isinstance(p, str))
        hardware = {
            "cpu_count": info.get("cpu_count"),
            "memory_gb": info.get("ram_gb"),
            "gpu_count": len(info.get("gpus") or []),
            "gpus": [g.get("name") for g in (info.get("gpus") or []) if isinstance(g, dict)],
            "os": info.get("os"),
        }
        digest = info.get("image_digest") or None
        if pkgs:
            py = info.get("python") or "unknown"
            env_row = ensure_environment(
                db,
                {
                    "env_hash": fp.env_hash(pkgs, py),
                    "python_version": py,
                    "platform_name": info.get("os"),
                    "packages": pkgs,
                    "engine_versions": fp.engine_versions(pkgs),
                },
            )
    else:
        env = current_environment()
        env_row = ensure_environment(db, env)
        digest = env.get("image_digest")
        hardware = fp.capture_hardware()
    rec = ReproRecord(
        workspace_id=trial.workspace_id,
        run_id=run.id,
        trial_id=trial.id,
        scope="trial",
        scope_key=trial.id,
        origin=origin,
        environment_id=env_row.id if env_row else None,
        image_digest=digest,
        seeds=seeds,
        hardware=hardware,
        warnings=determinism_warnings(
            {**snap, "model_id": trial.model_id},
            seeds=seeds,
            hardware=hardware,
            image_digest=digest,
            env_known=env_row is not None,
        ),
        captured_at=datetime.now(UTC),
    )
    db.add(rec)
    db.commit()
    return rec


class ClientRecord(Exception):
    """Raised for a refused client-logged record (carries the machine code)."""


def record_client(
    db: Session,
    run: Run,
    *,
    workspace_id: str,
    user_id: str | None,
    git_commit: str | None,
    git_dirty: bool | None,
    git_repo: str | None,
    data_hash: str | None,
    data_ref: dict[str, Any] | None,
    packages: list[str] | None,
    python_version: str | None,
    platform_name: str | None,
    image_digest: str | None,
    seeds: dict[str, Any] | None,
    hardware: dict[str, Any] | None,
    snapshot_for_warnings: dict[str, Any] | None = None,
) -> ReproRecord:
    """Store provenance a client logged for a code-based run (tracking API). Write once."""
    if _exists(db, run.id, "run"):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "repro_record_exists",
            "this run already has its reproducibility record; records are written once",
        )
    commit = fp.valid_commit(git_commit) if git_commit else None
    if git_commit and commit is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "repro_git_commit_invalid",
            "git_commit must be a hexadecimal commit id",
        )
    if data_hash is not None and not fp.is_sha256(data_hash):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "repro_data_hash_invalid",
            "data_hash must be a sha256 (64 hexadecimal characters)",
        )
    digest = None
    if image_digest:
        digest = image_digest.strip().lower()
        if not fp._DIGEST_RE.match(digest):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "repro_image_digest_invalid",
                "image_digest must be a sha256 digest (sha256:<64 hex>), not a tag",
            )
        if not digest.startswith("sha256:"):
            digest = f"sha256:{digest}"
    env_row = None
    if packages:
        pkgs = sorted({p.strip() for p in packages if isinstance(p, str) and "==" in p})[:5000]
        py = (python_version or "unknown")[:32]
        env_row = ensure_environment(
            db,
            {
                "env_hash": fp.env_hash(pkgs, py),
                "python_version": py,
                "platform_name": (platform_name or None) and platform_name[:160],
                "packages": pkgs,
                "engine_versions": fp.engine_versions(pkgs),
            },
        )
    git = {"git_commit": commit, "git_dirty": git_dirty}
    rec = ReproRecord(
        workspace_id=workspace_id,
        run_id=run.id,
        scope="run",
        scope_key="run",
        origin="client",
        data_hash=data_hash,
        data_hash_source="client" if data_hash else None,
        data_ref=data_ref or None,
        git_commit=commit,
        git_dirty=git_dirty,
        git_repo=fp._scrub_remote(git_repo),
        environment_id=env_row.id if env_row else None,
        image_digest=digest,
        seeds=seeds or {},
        hardware=hardware or None,
        warnings=determinism_warnings(
            snapshot_for_warnings or {},
            seeds=seeds or {},
            hardware=hardware,
            data_ref=data_ref,
            git=git,
            image_digest=digest,
            data_hash_known=bool(data_hash),
            env_known=env_row is not None,
        ),
        captured_at=datetime.now(UTC),
        created_by=user_id,
    )
    db.add(rec)
    db.commit()
    return rec


# ------------------------------------------------------------------ reading


def environment_dict(row: ReproEnvironment | None, *, packages: bool = False) -> dict[str, Any] | None:
    if row is None:
        return None
    out = {
        "env_hash": row.env_hash,
        "python_version": row.python_version,
        "platform_name": row.platform_name,
        "engine_versions": row.engine_versions or {},
        "package_count": len(row.packages or []),
    }
    if packages:
        out["packages"] = list(row.packages or [])
    return out


def record_dict(db: Session, rec: ReproRecord) -> dict[str, Any]:
    env = db.get(ReproEnvironment, rec.environment_id) if rec.environment_id else None
    return {
        "id": rec.id,
        "scope": rec.scope,
        "run_id": rec.run_id,
        "trial_id": rec.trial_id,
        "origin": rec.origin,
        "data_hash": rec.data_hash,
        "data_hash_source": rec.data_hash_source,
        "data_version": rec.data_version,
        "dataset_id": rec.dataset_id,
        "data_source_id": rec.data_source_id,
        "data_ref": rec.data_ref or {},
        "pipeline_spec_id": rec.pipeline_spec_id,
        "pipeline_spec_version": rec.pipeline_spec_version,
        "spec_hash": rec.spec_hash,
        "git_commit": rec.git_commit,
        "git_dirty": rec.git_dirty,
        "git_repo": rec.git_repo,
        "environment": environment_dict(env),
        "image_digest": rec.image_digest,
        "seeds": rec.seeds or {},
        "hardware": rec.hardware or {},
        "warnings": rec.warnings or [],
        "captured_at": rec.captured_at,
    }


def run_repro(db: Session, run_id: str) -> dict[str, Any]:
    """Run-level record plus its trials' records, with a roll-up of environments and warnings."""
    rows = list(
        db.scalars(
            select(ReproRecord).where(ReproRecord.run_id == run_id).order_by(ReproRecord.captured_at)
        )
    )
    run_rec = next((r for r in rows if r.scope == "run"), None)
    trial_recs = [r for r in rows if r.scope == "trial"]
    envs = {r.environment_id for r in trial_recs if r.environment_id}
    warnings: dict[str, dict[str, Any]] = {}
    for r in rows:
        for w in r.warnings or []:
            warnings.setdefault(w["code"], w)
    return {
        "run_id": run_id,
        "recorded": run_rec is not None,
        "run": record_dict(db, run_rec) if run_rec else None,
        "trials": [record_dict(db, r) for r in trial_recs],
        "environments_used": len(envs),
        "warnings": list(warnings.values()),
    }


def environment_for(db: Session, run_id: str, trial_id: str | None = None) -> ReproEnvironment | None:
    """The environment to lock for a run: a trial's, else any trial's, else the run's."""
    q = select(ReproRecord).where(ReproRecord.run_id == run_id, ReproRecord.environment_id.is_not(None))
    if trial_id:
        q = q.where(ReproRecord.trial_id == trial_id)
    else:
        q = q.order_by(ReproRecord.scope.desc(), ReproRecord.captured_at)  # 'trial' before 'run'
    rec = db.scalars(q).first()
    return db.get(ReproEnvironment, rec.environment_id) if rec and rec.environment_id else None


# ------------------------------------------------------------------ reproduce


def snapshot_to_payload(snap: dict[str, Any]) -> dict[str, Any]:
    """The ``RunCreate`` fields a run's snapshot replays."""
    payload: dict[str, Any] = {
        "plan": snap.get("plan") or "compare",
        "model_id": snap.get("model_id"),
        "plan_params": dict(snap.get("plan_params") or {}),
        "sklearn_dataset": snap.get("sklearn_dataset"),
        "data_inline": snap.get("data_inline"),
        "data_source_id": snap.get("data_source_id"),
        "target": snap.get("target"),
    }
    comp = snap.get("compute") or {}
    if comp.get("type") == "agent" and comp.get("agent_id"):
        payload["compute_agent_id"] = comp["agent_id"]
    return payload


def check_data_unchanged(db: Session, workspace_id: str, source: Run) -> dict[str, Any]:
    """Does the data the source run trained on still hash the same?

    ``{"checked", "match", "original", "current"}``. ``checked`` is false when the original had
    no hash (nothing to compare against).
    """
    snap = source.snapshot or {}
    rec = db.scalar(
        select(ReproRecord).where(ReproRecord.run_id == source.id, ReproRecord.scope_key == "run")
    )
    original = rec.data_hash if rec else None
    if not original:
        return {"checked": False, "match": None, "original": None, "current": None}
    current = None
    if snap.get("data_source_id"):
        from pycaret_server.db import DataSource

        ds = db.get(DataSource, snap["data_source_id"])
        if ds is not None:
            path = (ds.config or {}).get("path")
            if not path or ds.kind not in ("csv_upload", "csv", "excel", "parquet"):
                from pycaret_server.data_refresh import active_snapshot_path

                try:
                    path = active_snapshot_path(db, ds, user_id=source.created_by)
                except Exception:  # noqa: BLE001
                    path = None
            current = hash_upload(path, workspace_id, db)
    elif snap.get("data_inline"):
        current = fp.hash_rows(snap["data_inline"])
    elif snap.get("sklearn_dataset"):
        current = fp.hash_json({"sklearn_dataset": snap["sklearn_dataset"]})
    return {
        "checked": True,
        "match": current is not None and current == original,
        "original": original,
        "current": current,
    }


def _trial_rows(db: Session, run_id: str) -> list[dict[str, Any]]:
    return [
        {
            "id": t.id,
            "model_id": t.model_id,
            "kind": t.kind,
            "name": t.name or t.model_id,
            "status": t.status,
            "metrics": t.metrics or {},
            "rank": t.rank,
        }
        for t in db.scalars(select(Trial).where(Trial.run_id == run_id).order_by(Trial.created_at))
    ]


def _run_env_packages(db: Session, run_id: str) -> list[str] | None:
    env = environment_for(db, run_id)
    return list(env.packages or []) if env else None


def build_report(db: Session, rep: RunReproduction) -> dict[str, Any]:
    """Compare the source run and its repeat; the report stored on the reproduction."""
    trials = cmp.compare_trials(
        _trial_rows(db, rep.source_run_id),
        _trial_rows(db, rep.new_run_id) if rep.new_run_id else [],
        rtol=rep.rtol,
        atol=rep.atol,
    )
    env_diff = cmp.diff_environments(
        _run_env_packages(db, rep.source_run_id),
        _run_env_packages(db, rep.new_run_id) if rep.new_run_id else None,
    )
    src = run_repro(db, rep.source_run_id)
    new = run_repro(db, rep.new_run_id) if rep.new_run_id else {"warnings": []}
    return {
        "tolerance": {"rtol": rep.rtol, "atol": rep.atol},
        "verdict": "reproduced" if trials["match"] else "diverged",
        "trials": trials,
        "environment": env_diff,
        "data": (rep.request_info or {}).get("data"),
        "determinism_warnings": src["warnings"],
        "repeat_warnings": new["warnings"],
        "explanations": _explain(trials, env_diff, rep, src["warnings"]),
    }


def _explain(
    trials: dict[str, Any], env_diff: dict[str, Any], rep: RunReproduction, warnings: list[dict[str, Any]]
) -> list[str]:
    """Stable codes naming the likely causes of a divergence (the web translates them)."""
    if trials["match"]:
        return []
    out: list[str] = []
    if not env_diff["same"]:
        out.append("environment_changed")
    data = (rep.request_info or {}).get("data") or {}
    if data.get("checked") and not data.get("match"):
        out.append("data_changed")
    codes = {w["code"] for w in warnings}
    for code in ("no_seed", "gpu_boosting", "gpu_deep_learning", "parallel_boosting", "parallel_search", "time_budget"):
        if code in codes:
            out.append(code)
    if trials["only_in_original"] or trials["only_in_repeat"]:
        out.append("trials_differ")
    return out or ["unknown"]


def refresh_reproduction(db: Session, rep: RunReproduction) -> RunReproduction:
    """Move a reproduction to its final state once the repeated run ended (idempotent)."""
    if rep.status != "running":
        return rep
    new = db.get(Run, rep.new_run_id) if rep.new_run_id else None
    if new is None:
        rep.status = "failed"
    elif new.status in ("queued", "running"):
        return rep
    elif new.status == "cancelled":
        rep.status = "cancelled"
    elif new.status == "failed":
        rep.status = "failed"
        rep.report = {"verdict": "failed", "error": (new.error or "")[:500]}
    if rep.status == "running":
        report = build_report(db, rep)
        rep.report = report
        rep.status = report["verdict"]
    rep.completed_at = datetime.now(UTC)
    db.commit()
    return rep


def workspace_of_run(db: Session, run: Run) -> str | None:
    from pycaret_server.db import Project

    exp = db.get(Experiment, run.experiment_id)
    proj = db.get(Project, exp.project_id) if exp else None
    return proj.workspace_id if proj else None
