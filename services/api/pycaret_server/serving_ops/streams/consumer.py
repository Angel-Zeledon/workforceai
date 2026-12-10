"""One stream consumer: read a batch, score it, write the answers, record, ack.

Input message value (JSON): ``{"rows": [{...}, ...]}``, ``{"row": {...}}``, one object
(= one row) or a list of objects. A Redis entry without a ``value`` / ``data`` field is
read as one row made of its fields.

Output message (JSON, same key as the input when there is one)::

    {"input_id": "<message id>", "request_id": "...", "deployment": "<slug>",
     "predictions": [...], "model": {...}}                         # or
    {"input_id": "...", "deployment": "<slug>", "error": {"code", "message"}}

Every message is also recorded in the prediction table (``source = "stream"``), so
monitoring, drift and the monthly prediction count see stream traffic. Messages are
acknowledged only after the answers are written (at-least-once). When the month's
prediction volume is used up the consumer stops reading (nothing is acknowledged) and
shows ``monthly_prediction_limit_reached``.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, Pipeline
from pycaret_server.serving_ops.models import StreamConsumer
from pycaret_server.serving_ops.streams.sources import (
    KafkaSource,
    Message,
    RedisStreamSource,
    SourceUnavailable,
    StreamSource,
    redis_client,
)

_log = logging.getLogger("pycaret.serving_ops.streams")

KINDS = ("platform", "redis_streams", "kafka")
STARTS = ("latest", "earliest")
SECURITY_PROTOCOLS = ("PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL")


class BadMessage(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def platform_name(workspace_id: str, name: str) -> str:
    """Streams on the platform's own Redis live under the workspace's prefix."""
    return f"mymlflow:ws:{workspace_id}:{name}"


def parse_rows(value: Any, max_rows: int) -> list[dict]:
    """The rows of one message (``BadMessage`` with a code when it has none)."""
    data = value
    if isinstance(value, bytes | bytearray):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BadMessage("stream_message_not_json", "the message is not UTF-8 JSON") from exc
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except ValueError as exc:
            raise BadMessage("stream_message_not_json", "the message is not JSON") from exc
    if isinstance(data, dict) and isinstance(data.get("rows"), list):
        rows = data["rows"]
    elif isinstance(data, dict) and isinstance(data.get("row"), dict):
        rows = [data["row"]]
    elif isinstance(data, dict):
        rows = [data]
    elif isinstance(data, list):
        rows = data
    else:
        raise BadMessage("stream_message_no_rows", "the message holds no rows")
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise BadMessage("stream_message_no_rows", "the message holds no rows")
    if len(rows) > max_rows:
        raise BadMessage(
            "stream_message_too_many_rows", f"a message may hold at most {max_rows} rows"
        )
    return rows


def build_source(c: StreamConsumer, *, consumer_name: str) -> StreamSource:
    """Connect the consumer's broker (``SourceUnavailable`` with a code on failure)."""
    from pycaret_server.crypto import decrypt

    cfg = dict(c.config or {})
    group = cfg.get("group") or f"mymlflow-{c.id[:8]}"
    start = cfg.get("start") or "latest"
    if c.kind == "platform":
        s = get_settings()
        if s.runs_backend != "redis":
            raise SourceUnavailable(
                "stream_backend_unavailable", "this server has no Redis for platform streams"
            )
        out = cfg.get("output")
        return RedisStreamSource(
            redis_client(s.redis_url),
            input_stream=platform_name(c.workspace_id, cfg["input"]),
            output_stream=platform_name(c.workspace_id, out) if out else None,
            group=group,
            consumer=consumer_name,
            start=start,
        )
    secret = decrypt(c.secret) if c.secret else ""
    if c.kind == "redis_streams":
        from pycaret_server.serving_ops.streams.hosts import check_broker_url

        check_broker_url("redis_streams", secret)
        return RedisStreamSource(
            redis_client(secret),
            input_stream=cfg["input"],
            output_stream=cfg.get("output") or None,
            group=group,
            consumer=consumer_name,
            start=start,
        )
    if c.kind == "kafka":
        from pycaret_server.serving_ops.streams.hosts import check_broker_url

        check_broker_url("kafka", cfg.get("hosts") or "")
        return KafkaSource(
            bootstrap=cfg.get("hosts") or "",
            input_topic=cfg["input"],
            output_topic=cfg.get("output") or None,
            group=group,
            start=start,
            security_protocol=cfg.get("security_protocol") or None,
            username=cfg.get("username") or None,
            password=secret or None,
        )
    raise SourceUnavailable("stream_kind_invalid", f"unknown stream kind {c.kind!r}")


class ConsumerRunner:
    """Runs one consumer's batches (one thread per consumer in the supervisor)."""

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

    def source(self, c: StreamConsumer) -> StreamSource:
        if self._source is None:
            self._source = build_source(c, consumer_name=self._name)
        return self._source

    def close(self) -> None:
        if self._source is not None:
            self._source.close()
            self._source = None

    def run_batch(self) -> int:
        """Process at most one batch; returns the number of messages handled."""
        from pycaret_server.billing.account_limits import check_endpoint_predictions
        from pycaret_server.errors import ApiError

        with self._factory() as db:
            c = db.get(StreamConsumer, self.consumer_id)
            if c is None or not c.enabled:
                return 0
            d = db.get(Deployment, c.deployment_id)
            if d is None or d.status != "active" or not d.pipeline_id:
                self._fail(db, c, "deployment_not_serving", "the deployment is not serving")
                return 0
            pipe = db.get(Pipeline, d.pipeline_id)
            if pipe is None:
                self._fail(db, c, "deployment_not_serving", "the deployment is not serving")
                return 0
            cfg = dict(c.config or {})
            settings = get_settings()
            max_batch = max(1, min(int(cfg.get("max_batch") or 50), settings.stream_max_batch))
            per_second = max(1, min(int(cfg.get("max_per_second") or 50), settings.stream_max_per_second))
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

            parsed: list[tuple[Message, list[dict] | None, BadMessage | None]] = []
            for m in msgs:
                try:
                    parsed.append((m, parse_rows(m.value, settings.stream_max_rows_per_message), None))
                except BadMessage as exc:
                    parsed.append((m, None, exc))
            total = sum(len(r) for _, r, _ in parsed if r)
            try:
                check_endpoint_predictions(db, d.workspace_id, total)
            except ApiError as exc:
                self._fail(db, c, exc.code, str(exc.detail))
                return 0

            answers = self._score(db, d, pipe.stored_path, parsed)
            out_items: list[tuple[str | None, bytes]] = []
            for m, body in answers:
                out_items.append((m.key, json.dumps(body, default=str, separators=(",", ":")).encode()))
            try:
                src.write(out_items)
            except Exception as exc:  # noqa: BLE001 - nothing acked: re-delivered later
                db.rollback()
                self.close()
                self._fail(db, c, "stream_write_failed", f"{type(exc).__name__}: {exc}")
                return 0
            db.commit()  # the prediction records
            try:
                src.ack([m for m, _ in answers])
            except Exception as exc:  # noqa: BLE001
                self.close()
                self._fail(db, c, "stream_connection_failed", f"{type(exc).__name__}: {exc}")
                return len(answers)
            c = db.get(StreamConsumer, self.consumer_id)
            if c is not None:
                c.processed_messages = (c.processed_messages or 0) + len(answers)
                c.processed_rows = (c.processed_rows or 0) + total
                c.error_count = (c.error_count or 0) + sum(1 for _, b in answers if "error" in b)
                c.last_message_at = datetime.now(UTC)
                c.state = "running"
                c.last_error = None
                db.commit()
        # Rate limit: at most ``per_second`` messages per second on average.
        min_gap = len(answers) / per_second
        wait = self._last_batch_at + min_gap - time.monotonic()
        if wait > 0:
            time.sleep(min(wait, 5.0))
        self._last_batch_at = time.monotonic()
        return len(answers)

    def _score(
        self,
        db: Session,
        d: Deployment,
        path: str,
        parsed: list[tuple[Message, list[dict] | None, BadMessage | None]],
    ) -> list[tuple[Message, dict[str, Any]]]:
        from pycaret_server.api.deployments import apply_decision_rule
        from pycaret_server.errors import coded_params
        from pycaret_server.model_identity import deployment_model_block
        from pycaret_server.serving_ops import gateway
        from pycaret_server.serving_ops.records import log_prediction

        target = gateway.resolve(db, d)
        model = None
        try:
            model = deployment_model_block(db, d)
        except Exception:  # noqa: BLE001 - decoration
            model = None
        good = [(m, rows) for m, rows, err in parsed if rows is not None]
        by_id: dict[str, list[dict]] = {}
        latency_each: dict[str, float] = {}
        # All good messages in one call (the runtime batches them anyway); one by one on failure.
        if good:
            all_rows = [r for _, rows in good for r in rows]
            try:
                preds, latency, _ignored = target.predict(d.endpoint_slug, path, all_rows)
                if len(preds) != len(all_rows):
                    raise ValueError("answer count mismatch")
                pos = 0
                for m, rows in good:
                    part = [{**p, "index": i} for i, p in enumerate(preds[pos : pos + len(rows)])]
                    pos += len(rows)
                    by_id[m.id] = part
                    latency_each[m.id] = latency
            except Exception:  # noqa: BLE001 - retried per message below
                by_id.clear()
        out: list[tuple[Message, dict[str, Any]]] = []
        for m, rows, err in parsed:
            request_id = str(uuid.uuid4())
            base = {"input_id": m.id, "request_id": request_id, "deployment": d.endpoint_slug}
            if err is not None:
                out.append((m, {**base, "error": {"code": err.code, "message": str(err)}}))
                continue
            assert rows is not None
            preds = by_id.get(m.id)
            latency = latency_each.get(m.id)
            error: Exception | None = None
            if preds is None:
                try:
                    preds, latency, _ig = target.predict(d.endpoint_slug, path, rows)
                except Exception as exc:  # noqa: BLE001 - this message only
                    error = exc
            if error is not None:
                code, _params = coded_params(error)
                out.append(
                    (
                        m,
                        {
                            **base,
                            "error": {
                                "code": code or "prediction_failed",
                                "message": str(getattr(error, "detail", None) or error)[:500],
                            },
                        },
                    )
                )
                log_prediction(
                    db, d, request_id=request_id, rows=rows, preds=None, latency_ms=None,
                    error=f"{type(error).__name__}: {error}", source="stream",
                    meta={"stream_consumer_id": self.consumer_id, "input_id": m.id},
                )
                continue
            assert preds is not None
            rule = apply_decision_rule(d, preds)
            body = {**base, "predictions": preds, "model": model}
            if rule:
                body["decision_rule"] = rule
            out.append((m, body))
            log_prediction(
                db, d, request_id=request_id, rows=rows, preds=preds, latency_ms=latency,
                source="stream", meta={"stream_consumer_id": self.consumer_id, "input_id": m.id},
            )
        return out

    def _fail(self, db: Session, c: StreamConsumer, code: str, message: str) -> None:
        c.state = "error"
        c.last_error = f"{code}: {message}"[:500]
        db.commit()
