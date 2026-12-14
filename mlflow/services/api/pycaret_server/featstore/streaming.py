"""Streaming feature ingestion: rows pushed through a broker land in a view's online store.

Reuses the serving stream consumers' plumbing (broker kinds ``platform`` / ``redis_streams`` /
``kafka``, host checks, consumer groups, database leases, the supervisor): a
:class:`FeatureStreamIngest` row is claimed by one supervisor, and :class:`IngestRunner` reads
a batch, judges each row, merges it into the view's online store and only then acknowledges
the messages (at least once; applying a row twice gives the same result).

Message value (JSON): ``{"rows": [...]}``, ``{"row": {...}}``, one object, or a list of objects.
A row carries the view's entity key column(s), the event time (``timestamp_column``; "now"
when the view has none) and any of its features. A feature missing from a row keeps its
previous value (a partial update); a row older than the stored one for the same entity is
ignored (out-of-order arrival). A row without a key, with an unreadable time or with no
feature at all is rejected, and so is a row that breaks a ``fail`` row-level rule of the
attached validation suite; rejected rows of a suite are quarantined with the reasons.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import FeatureView
from pycaret_server.featstore import stores
from pycaret_server.featstore.definition import entity_key, jsonable, to_utc_times
from pycaret_server.featstore.models import FeatureStreamIngest
from pycaret_server.serving_ops.streams.consumer import BadMessage, build_source, parse_rows
from pycaret_server.serving_ops.streams.sources import Message, SourceUnavailable, StreamSource

_log = logging.getLogger("pycaret.featstore.streaming")

#: Rejections kept on the ingest row for the UI.
MAX_RECENT = 20


def judge_rows(
    view: FeatureView, rows: list[dict[str, Any]], now: datetime
) -> tuple[list[tuple[int, str, Any]], list[tuple[int, str, str]]]:
    """Split ``rows`` into ``(index, entity key, event time)`` accepted and ``(index, code, text)`` rejected."""
    import pandas as pd

    names = {f["name"] for f in view.features}
    if view.timestamp_column:
        raw = pd.Series([r.get(view.timestamp_column) for r in rows], dtype="object")
        # to_utc_times handles numbers (epoch) and text; an all-missing column parses to NaT.
        try:
            times = to_utc_times(raw)
        except Exception:  # noqa: BLE001 - mixed junk: nothing parses
            times = pd.Series(pd.NaT, index=raw.index, dtype="datetime64[ns, UTC]")
    else:
        times = None
    accepted: list[tuple[int, str, Any]] = []
    rejected: list[tuple[int, str, str]] = []
    for i, r in enumerate(rows):
        key = entity_key([r.get(k) for k in view.entity_keys])
        if key is None:
            rejected.append((i, "feature_row_missing_key", "the row has no value for an entity key column"))
            continue
        if not any(f in r for f in names):
            rejected.append((i, "feature_row_no_features", "the row carries none of the view's features"))
            continue
        if times is not None:
            t = times.iloc[i]
            if pd.isna(t):
                rejected.append((i, "feature_row_bad_time", "the event time is missing or not a date"))
                continue
            event = t.to_pydatetime()
        else:
            event = now
        accepted.append((i, key, event))
    return accepted, rejected


def merge_rows(
    view: FeatureView,
    rows: list[dict[str, Any]],
    accepted: list[tuple[int, str, Any]],
    existing: dict[str, stores.OnlineValue],
) -> tuple[list[stores.Record], int]:
    """Records to write (one per entity, later rows win) and how many rows were stale (ignored)."""
    names = [f["name"] for f in view.features]
    pending: dict[str, stores.Record] = {}
    stale = 0
    for i, key, event in accepted:
        base_values: dict[str, Any] | None
        base_at: datetime | None
        if key in pending:
            base_values, base_at = pending[key].values, pending[key].event_at
        elif key in existing:
            base_values, base_at = existing[key].values, existing[key].event_at
        else:
            base_values, base_at = None, None
        if base_at is not None and view.timestamp_column and event < _aware(base_at):
            stale += 1
            continue
        values = dict(base_values) if base_values else {n: None for n in names}
        for n in names:
            if n in rows[i]:
                values[n] = jsonable(rows[i][n])
        pending[key] = stores.Record(entity_key=key, values=values, event_at=event)
    return list(pending.values()), stale


def _aware(v: datetime) -> datetime:
    return v if v.tzinfo else v.replace(tzinfo=UTC)


class IngestRunner:
    """Runs one ingest's batches (one thread per ingest in the supervisor)."""

    def __init__(
        self,
        consumer_id: str,
        session_factory: Callable[[], Session],
        *,
        source: StreamSource | None = None,
        consumer_name: str = "mymlflow",
        block_ms: int = 1000,
    ) -> None:
        self.consumer_id = consumer_id
        self._factory = session_factory
        self._source = source
        self._name = consumer_name
        self.block_ms = block_ms
        self._last_batch_at = 0.0

    def source(self, c: FeatureStreamIngest) -> StreamSource:
        if self._source is None:
            self._source = build_source(c, consumer_name=self._name)  # type: ignore[arg-type]
        return self._source

    def close(self) -> None:
        if self._source is not None:
            self._source.close()
            self._source = None

    def run_batch(self) -> int:  # noqa: C901, PLR0911, PLR0912, PLR0915
        """Process at most one batch; returns the number of messages handled."""
        from pycaret_server.billing import plans

        with self._factory() as db:
            c = db.get(FeatureStreamIngest, self.consumer_id)
            if c is None or not c.enabled:
                return 0
            view = db.get(FeatureView, c.feature_view_id)
            if view is None or view.status != "active" or not view.online_enabled:
                self._fail(db, c, "featstore_online_disabled", "online serving is off for this feature view")
                return 0
            cfg = dict(c.config or {})
            settings = get_settings()
            max_batch = max(1, min(int(cfg.get("max_batch") or 50), settings.stream_max_batch))
            per_second = max(1, min(int(cfg.get("max_per_second") or 200), settings.stream_max_per_second))
            try:
                src = self.source(c)
                msgs = src.read(max_batch, self.block_ms)
            except SourceUnavailable as exc:
                self._fail(db, c, exc.code, str(exc))
                return 0
            except Exception as exc:  # noqa: BLE001 - broker errors stop this consumer
                self.close()
                self._fail(db, c, "stream_connection_failed", f"{type(exc).__name__}: {exc}")
                return 0
            if not msgs:
                if c.state != "running":
                    c.state = "running"
                    c.last_error = None
                    db.commit()
                return 0

            rows: list[dict[str, Any]] = []
            bad_messages = 0
            rejects: list[dict[str, str]] = []
            for m in msgs:
                try:
                    rows.extend(parse_rows(m.value, settings.stream_max_rows_per_message))
                except BadMessage as exc:
                    bad_messages += 1
                    rejects.append({"code": exc.code, "message": str(exc)[:200]})
            now = datetime.now(UTC)
            accepted, rejected = judge_rows(view, rows, now)
            for _i, code, text in rejected:
                rejects.append({"code": code, "message": text})
            # Row-level rules of the attached suite.
            quarantined = 0
            if c.suite_id and accepted:
                accepted, extra, quarantined = self._validate(db, c, view, rows, accepted)
                rejects.extend(extra)
            rejected_total = len(rejected) + quarantined + bad_messages

            store = stores.store_for(view)
            try:
                existing = store.fetch(db, view, sorted({k for _, k, _ in accepted}))
                records, stale = merge_rows(view, rows, accepted, existing)
                new_keys = sum(1 for r in records if r.entity_key not in existing)
                _plan, limits = plans._workspace_limits(db, view.workspace_id)
                cap = None if limits is None else limits.max_online_feature_rows
                if cap is not None and new_keys:
                    from pycaret_server.billing.account_limits import online_feature_row_count

                    used = online_feature_row_count(db, view.workspace_id)
                    if used + new_keys > cap:
                        db.rollback()
                        self._fail(
                            db, c, "online_feature_rows_limit_reached",
                            f"the online store would pass {cap} rows",
                        )
                        return 0
                if records:
                    store.upsert(db, view, records, now)
                    view.online_row_count = store.count(db, view)
                    newest = max((r.event_at for r in records if r.event_at is not None), default=None)
                    if newest is not None and (view.newest_event_at is None or _aware(view.newest_event_at) < newest):
                        view.newest_event_at = newest
                    view.last_materialized_at = now
                    view.last_materialization_status = "ok"
                    view.last_error_code = None
                    view.last_error_params = None
                db.commit()
            except Exception as exc:  # noqa: BLE001 - nothing acked: re-delivered later
                db.rollback()
                code = getattr(exc, "code", None) or "featstore_materialize_failed"
                self._fail(db, c, str(code), f"{type(exc).__name__}: {exc}")
                return 0
            stores.CACHE.invalidate(view.id)
            try:
                src.ack(msgs)
            except Exception as exc:  # noqa: BLE001
                self.close()
                self._fail(db, c, "stream_connection_failed", f"{type(exc).__name__}: {exc}")
                return len(msgs)
            c = db.get(FeatureStreamIngest, self.consumer_id)
            if c is not None:
                c.processed_messages = (c.processed_messages or 0) + len(msgs)
                c.processed_rows = (c.processed_rows or 0) + len(records) + stale
                c.rejected_rows = (c.rejected_rows or 0) + rejected_total
                c.error_count = (c.error_count or 0) + bad_messages
                if rejects:
                    stamp = now.isoformat()
                    keep = [{"at": stamp, **r} for r in rejects] + list(c.recent_rejects or [])
                    c.recent_rejects = keep[:MAX_RECENT]
                c.last_message_at = now
                c.state = "running"
                c.last_error = None
                db.commit()
        # Rate limit: at most ``per_second`` messages per second on average.
        min_gap = len(msgs) / per_second
        wait = self._last_batch_at + min_gap - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, 5.0))
        self._last_batch_at = time.monotonic()
        return len(msgs)

    def _validate(
        self,
        db: Session,
        c: FeatureStreamIngest,
        view: FeatureView,
        rows: list[dict[str, Any]],
        accepted: list[tuple[int, str, Any]],
    ) -> tuple[list[tuple[int, str, Any]], list[dict[str, str]], int]:
        """Drop the accepted rows that break the suite's ``fail`` row-level rules (quarantined)."""
        import numpy as np
        import pandas as pd

        from pycaret_server.dataval import quarantine, rules
        from pycaret_server.dataval.models import DataSuite

        suite = db.get(DataSuite, c.suite_id) if c.suite_id else None
        if suite is None or suite.workspace_id != c.workspace_id or not suite.enabled:
            return accepted, [], 0
        frame = pd.DataFrame([rows[i] for i, _k, _t in accepted])
        items, total, mask = rules.quarantine_plan(frame, list(suite.rules or []), limit=quarantine.MAX_PER_RUN)
        if not total:
            return accepted, [], 0
        bad_positions = {int(p) for p in np.flatnonzero(mask.to_numpy())}
        stored = [
            (quarantine.plain_row(rows[accepted[it["position"]][0]]), it["reasons"], None) for it in items
        ]
        quarantine.store_rows(
            db,
            workspace_id=c.workspace_id,
            suite_id=suite.id,
            items=stored,
            origin="stream",
            stream_ingest_id=c.id,
            data_source_id=suite.data_source_id,
        )
        good = [a for pos, a in enumerate(accepted) if pos not in bad_positions]
        return good, [{"code": "feature_row_failed_validation", "message": "a row broke a validation rule"}], total

    def _fail(self, db: Session, c: FeatureStreamIngest, code: str, message: str) -> None:
        c.state = "error"
        c.last_error = f"{code}: {message}"[:500]
        db.commit()
