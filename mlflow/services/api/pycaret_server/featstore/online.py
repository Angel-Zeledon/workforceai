"""Online store: publish the newest values per entity, read them at prediction time.

Materialization reads the view's data source, keeps the newest row of every
entity (by event time when the view has one), and replaces the view's rows in
``feature_online_rows`` in one transaction (readers see the old or the new
set, never half). Entities that left the source are removed. Statistics and
drift of the new values are stored on the run and the view.

The values live in the view's backend (``FeatureView.online_store``: the database table or
Redis, see :mod:`.stores`); lookups go through a short in-process cache.

Lookups read one indexed row per entity. A row older than the view's
lookback (TTL) counts as missing ("expired"): a stale value is not served.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    DataSource,
    Deployment,
    DeploymentFeatureLookup,
    FeatureMaterialization,
    FeatureView,
)
from pycaret_server.errors import ApiError
from pycaret_server.featstore import stats as stats_mod
from pycaret_server.featstore import stores
from pycaret_server.featstore.definition import entity_key, jsonable, to_utc_times

_log = logging.getLogger(__name__)

#: Entities one online read may ask for.
MAX_ENTITIES = 1000
#: Keys per ``IN (...)`` query when a whole frame is enriched.
_CHUNK = 500


def _utc(v: datetime | None) -> datetime | None:
    if v is not None and v.tzinfo is None:
        return v.replace(tzinfo=UTC)
    return v


# ---------------------------------------------------------------- source


def read_view_source(db: Session, view: FeatureView) -> Any:
    """The view's source table (coded errors when it is gone or lacks columns)."""
    ds = db.get(DataSource, view.data_source_id) if view.data_source_id else None
    if ds is None or ds.workspace_id != view.workspace_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_source_missing",
            "the data source of this feature view was deleted; point a new version at another one",
        )
    from pycaret_server.api.data_sources import read_source_frame

    frame = read_source_frame(db, ds)
    frame.columns = [str(c) for c in frame.columns]
    wanted = list(view.entity_keys) + [f["name"] for f in view.features]
    if view.timestamp_column:
        wanted.append(view.timestamp_column)
    missing = [c for c in wanted if c not in frame.columns]
    if missing:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_source_columns_gone",
            f"the data source no longer has these columns: {', '.join(missing[:10])}",
            columns=", ".join(missing[:10]),
        )
    return frame


def latest_per_entity(view: FeatureView, frame: Any) -> Any:
    """One row per entity key: the newest by event time (the last one when untimed)."""
    keys = [
        entity_key(list(v))
        for v in frame[list(view.entity_keys)].itertuples(index=False, name=None)
    ]
    out = frame.copy()
    out["__key"] = keys
    out = out[out["__key"].notna()]
    if view.timestamp_column:
        out["__t"] = to_utc_times(out[view.timestamp_column])
        out = out.dropna(subset=["__t"]).sort_values("__t", kind="mergesort")
    return out.drop_duplicates(subset=["__key"], keep="last")


# ---------------------------------------------------------- materialization


@dataclass
class MaterializeOutcome:
    run: FeatureMaterialization
    error: ApiError | None = None


def materialize(
    db: Session, view: FeatureView, *, trigger: str, user_id: str | None
) -> MaterializeOutcome:
    """Refresh the online store of ``view``; never raises for source problems.

    A failure is recorded on the run and the view (``last_error_code``) and
    returned so the API can answer with it; the old online rows stay.
    """
    from pycaret_server.billing.account_limits import check_online_feature_rows

    started = datetime.now(UTC)
    run = FeatureMaterialization(
        feature_view_id=view.id,
        workspace_id=view.workspace_id,
        trigger=trigger,
        status="running",
        started_at=started,
        created_by=user_id,
    )
    db.add(run)
    db.commit()
    published: stores.Published | None = None
    try:
        frame = read_view_source(db, view)
        latest = latest_per_entity(view, frame)
        check_online_feature_rows(db, view.workspace_id, view_id=view.id, rows=len(latest))
        names = [f["name"] for f in view.features]
        now = datetime.now(UTC)
        records = []
        times = latest["__t"].tolist() if "__t" in latest else [None] * len(latest)
        for key, t, values in zip(
            latest["__key"].tolist(), times, latest[names].to_dict("records"), strict=False
        ):
            records.append(
                stores.Record(
                    entity_key=key,
                    values={k: jsonable(v) for k, v in values.items()},
                    event_at=t.to_pydatetime() if t is not None and hasattr(t, "to_pydatetime") else None,
                )
            )
        published = stores.store_for(view).publish(db, view, records, now)
        current = latest[names]
        st = stats_mod.compute_stats(current, view.features)
        baseline = view.baseline
        if not baseline:
            view.baseline = stats_mod.baseline_from(current, view.features)
            dr = None
        else:
            dr = stats_mod.drift(baseline, current, view.features)
        st["drift"] = dr
        newest = max((r.event_at for r in records if r.event_at is not None), default=None)
        run.status = "ok"
        run.rows_read = int(len(frame))
        run.rows_written = len(records)
        run.rows_deleted = published.deleted
        run.stats = {k: v for k, v in st.items() if k != "drift"}
        run.drift = dr
        run.finished_at = datetime.now(UTC)
        view.stats = st
        view.online_row_count = len(records)
        view.newest_event_at = newest
        view.last_materialized_at = run.finished_at
        view.last_materialization_status = "ok"
        view.last_error_code = None
        view.last_error_params = None
        db.commit()
        published.finalize()
        stores.CACHE.invalidate(view.id)
        return MaterializeOutcome(run=run)
    except ApiError as exc:
        db.rollback()
        if published is not None:
            published.abort()
        return _failed(db, view.id, run.id, exc.code, exc)
    except Exception as exc:  # noqa: BLE001 - recorded on the run, details in the log
        _log.exception("materialization of feature view %s failed", view.id)
        db.rollback()
        if published is not None:
            published.abort()
        err = ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "featstore_materialize_failed",
            "the online store could not be refreshed; the previous values are still served",
        )
        return _failed(db, view.id, run.id, err.code, err)


def _failed(db: Session, view_id: str, run_id: str, code: str, err: ApiError) -> MaterializeOutcome:
    view = db.get(FeatureView, view_id)
    run = db.get(FeatureMaterialization, run_id)
    now = datetime.now(UTC)
    if run is not None:
        run.status = "error"
        run.error_code = code
        run.error_params = dict(err.params) or None
        run.finished_at = now
    if view is not None:
        view.last_materialization_status = "error"
        view.last_error_code = code
        view.last_error_params = dict(err.params) or None
    db.commit()
    return MaterializeOutcome(run=run, error=err)  # type: ignore[arg-type]


def clear_online(db: Session, view: FeatureView) -> None:
    """Drop the view's online rows (online serving switched off, view archived)."""
    stores.store_for(view).clear(db, view)
    stores.CACHE.invalidate(view.id)
    view.online_row_count = 0


# ------------------------------------------------------------------ lookups


def _expired(view: FeatureView, row: stores.OnlineValue, now: datetime) -> bool:
    if not view.ttl_seconds or row.event_at is None:
        return False
    return _utc(row.event_at) < now - timedelta(seconds=view.ttl_seconds)


def fetch(db: Session, view: FeatureView, keys: list[str]) -> dict[str, stores.OnlineValue]:
    """Online values of ``view`` by entity key (missing keys absent), through the cache."""
    return stores.fetch_cached(db, view, keys)


def get_online(
    db: Session, view: FeatureView, entities: list[dict[str, Any]], features: list[str] | None
) -> list[dict[str, Any]]:
    """Feature values for each entity: ``status`` found / missing / expired / no_key."""
    names = [f["name"] for f in view.features]
    wanted = [f for f in (features or names) if f in names] or names
    keys = [entity_key([e.get(k) for k in view.entity_keys]) for e in entities]
    rows = fetch(db, view, [k for k in keys if k is not None])
    now = datetime.now(UTC)
    out: list[dict[str, Any]] = []
    for e, k in zip(entities, keys, strict=False):
        entity = {kk: e.get(kk) for kk in view.entity_keys}
        row = rows.get(k) if k is not None else None
        if k is None:
            st, values, event_at = "no_key", None, None
        elif row is None:
            st, values, event_at = "missing", None, None
        elif _expired(view, row, now):
            st, values, event_at = "expired", None, _utc(row.event_at)
        else:
            st = "found"
            values = {f: (row.values or {}).get(f) for f in wanted}
            event_at = _utc(row.event_at)
        out.append(
            {
                "entity": entity,
                "status": st,
                "values": values,
                "event_at": event_at.isoformat() if event_at else None,
            }
        )
    return out


# ------------------------------------------------------- deployment serving


def lookups_of(db: Session, d: Deployment) -> list[tuple[DeploymentFeatureLookup, FeatureView]]:
    rows = db.scalars(
        select(DeploymentFeatureLookup).where(DeploymentFeatureLookup.deployment_id == d.id)
    ).all()
    out = []
    for lk in rows:
        view = db.get(FeatureView, lk.feature_view_id)
        if view is not None and view.workspace_id == d.workspace_id:
            out.append((lk, view))
    return out


def transforms_of(db: Session, d: Deployment) -> list[Any]:
    """The deployment's on-demand transform sets, in the order they apply."""
    from pycaret_server.featstore.models import DeploymentFeatureTransform, FeatureTransform

    rows = db.execute(
        select(FeatureTransform)
        .join(DeploymentFeatureTransform, DeploymentFeatureTransform.transform_id == FeatureTransform.id)
        .where(DeploymentFeatureTransform.deployment_id == d.id)
        .order_by(DeploymentFeatureTransform.position, FeatureTransform.name)
    ).scalars()
    return [t for t in rows if t.workspace_id == d.workspace_id]


def _fields(lk: DeploymentFeatureLookup, view: FeatureView) -> list[str]:
    km = lk.key_map or {}
    return [str(km.get(k) or k) for k in view.entity_keys]


def _features(lk: DeploymentFeatureLookup, view: FeatureView) -> list[str]:
    names = [f["name"] for f in view.features]
    return [f for f in (lk.features or names) if f in names]


def enrich_rows(db: Session, d: Deployment, rows: list[Any]) -> dict[str, Any] | None:
    """Fill the deployment's declared features into ``rows`` (in place).

    A value the caller sent wins; an entity with no (fresh) online row gets
    ``null`` for those features, which the model treats as a missing value.
    Returns ``{"found", "missing", "views"}`` or ``None`` when the deployment
    declares no lookups.
    """
    pairs = lookups_of(db, d)
    tsets = transforms_of(db, d)
    if not pairs and not tsets:
        return None
    now = datetime.now(UTC)
    found = missing = 0
    views: list[dict[str, Any]] = []
    for lk, view in pairs:
        fields = _fields(lk, view)
        feats = _features(lk, view)
        keys = [
            entity_key([r.get(f) for f in fields]) if isinstance(r, dict) else None for r in rows
        ]
        online = fetch(db, view, [k for k in keys if k is not None])
        v_found = 0
        for r, k in zip(rows, keys, strict=False):
            if not isinstance(r, dict):
                continue
            row = online.get(k) if k is not None else None
            if row is not None and _expired(view, row, now):
                row = None
            values = (row.values or {}) if row is not None else {}
            if row is not None:
                v_found += 1
            for f in feats:
                if r.get(f) is None:
                    r[f] = values.get(f)
        found += v_found
        missing += len(rows) - v_found
        views.append({"feature_view": view.name, "version": view.version, "found": v_found})
    out: dict[str, Any] = {"found": found, "missing": missing, "views": views}
    if tsets:
        from pycaret_server.config import get_settings
        from pycaret_server.featstore import transforms

        if len(rows) > get_settings().feature_transform_max_rows:
            out["transforms"] = {"sets": [], "errors": {"*": "featstore_transform_too_many_rows"}}
        else:
            out["transforms"] = transforms.apply_rows(rows, tsets)
    return out


def enrich_frame(db: Session, d: Deployment, frame: Any) -> tuple[Any, dict[str, Any] | None]:
    """Same as :func:`enrich_rows` for a batch table (returns a new frame)."""
    pairs = lookups_of(db, d)
    tsets = transforms_of(db, d)
    if not pairs and not tsets:
        return frame, None
    out = frame.copy()
    out.columns = [str(c) for c in out.columns]
    now = datetime.now(UTC)
    info: dict[str, Any] = {"found": 0, "missing": 0, "views": []}
    for lk, view in pairs:
        fields = _fields(lk, view)
        feats = _features(lk, view)
        if any(f not in out.columns for f in fields):
            keys = [None] * len(out)
        else:
            keys = [entity_key(list(v)) for v in out[fields].itertuples(index=False, name=None)]
        online = fetch(db, view, [k for k in keys if k is not None])
        values_per_row: list[dict[str, Any]] = []
        v_found = 0
        for k in keys:
            row = online.get(k) if k is not None else None
            if row is not None and _expired(view, row, now):
                row = None
            if row is not None:
                v_found += 1
            values_per_row.append((row.values or {}) if row is not None else {})
        for f in feats:
            filled = [vals.get(f) for vals in values_per_row]
            if f in out.columns:
                out[f] = out[f].where(out[f].notna(), filled)
            else:
                out[f] = filled
        info["found"] += v_found
        info["missing"] += len(out) - v_found
        info["views"].append({"feature_view": view.name, "version": view.version, "found": v_found})
    if tsets:
        from pycaret_server.featstore import transforms

        out, info["transforms"] = transforms.apply_frame(out, tsets)
    return out, info


# ---------------------------------------------------------------- benchmark


def benchmark(db: Session, view: FeatureView, samples: int = 200) -> dict[str, Any]:
    """Latency of single-entity reads from the view's online store (cache bypassed).

    Reads ``samples`` stored keys one at a time and reports percentiles in milliseconds, so the
    owner can see what a prediction request pays for its lookup.
    """
    import statistics
    import time

    store = stores.store_for(view)
    keys = store.sample_keys(db, view, max(1, min(int(samples), 1000)))
    if not keys:
        return {"store": view.online_store, "samples": 0, "p50_ms": None, "p95_ms": None, "p99_ms": None}
    # Warm the connection / statement once so the first read does not skew the percentiles.
    store.fetch(db, view, keys[:1])
    times: list[float] = []
    for i in range(max(1, min(int(samples), 1000))):
        k = keys[i % len(keys)]
        t0 = time.perf_counter()
        store.fetch(db, view, [k])
        times.append((time.perf_counter() - t0) * 1000.0)
    times.sort()

    def pct(p: float) -> float:
        return round(times[min(len(times) - 1, int(p * len(times)))], 3)

    return {
        "store": view.online_store,
        "samples": len(times),
        "p50_ms": pct(0.50),
        "p95_ms": pct(0.95),
        "p99_ms": pct(0.99),
        "mean_ms": round(statistics.fmean(times), 3),
        "cache": stores.CACHE.stats(),
    }
