"""Audit-log streams: ship a workspace's audit rows to a SIEM or to write-once storage.

Three destinations:

* ``syslog``  -- RFC 5424 messages over UDP or TCP (one JSON record per message);
* ``http``    -- JSON over HTTPS: a ``{"events": [...]}`` batch, or Splunk HEC events;
* ``s3``      -- one NDJSON object per batch with S3 Object Lock retention (compliance or
  governance mode), so shipped rows cannot be changed or deleted until the retention ends.

Delivery is at least once and in order: a sink remembers the last row it delivered (created_at, id),
a batch that fails is retried from the same place, and rows younger than a few seconds wait so a
late commit keeps its place. Each record carries the hash-chain fields of the audit log
(``chain_seq``, ``prev_hash``, ``entry_hash``) so the receiver can verify the chain itself.
"""

from __future__ import annotations

import json
import logging
import socket
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from pycaret_server import audit_export
from pycaret_server.crypto import decrypt
from pycaret_server.db import AuditLog, User
from pycaret_server.errors import ApiError
from pycaret_server.govern2 import net
from pycaret_server.govern2.models import AuditSink

_log = logging.getLogger(__name__)

KINDS = ("syslog", "http", "s3")
HTTP_STYLES = ("json", "splunk_hec")
MAX_BATCHES_PER_TICK = 5
_LOCK_MODES = ("COMPLIANCE", "GOVERNANCE")

#: Injected by tests: ``factory(config, secret) -> client`` with ``put_object``.
_s3_factory: Callable[[dict[str, Any], dict[str, Any]], Any] | None = None


def set_s3_factory(factory: Callable[[dict[str, Any], dict[str, Any]], Any] | None) -> None:
    global _s3_factory
    _s3_factory = factory


class SinkError(RuntimeError):
    """A destination refused or could not be reached (message is safe to store)."""


# ------------------------------------------------------------------ config


def clean_config(kind: str, raw: dict[str, Any], secret: Any) -> tuple[dict[str, Any], str | None]:
    """``(config, secret_json)`` of a sink: validated, with the credential kept apart."""
    from pycaret_server.security.destinations import require_public_destination
    from pycaret_server.security.egress import EgressBlockedError, check_host

    def bad(field: str, message: str) -> ApiError:
        return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "audit_sink_config_invalid", message, field=field)

    if kind == "syslog":
        host = str(raw.get("host") or "").strip()
        if not host:
            raise bad("host", "host is required")
        port = int(raw.get("port") or 514)
        if not 1 <= port <= 65535:
            raise bad("port", "port is not valid")
        proto = str(raw.get("protocol") or "udp").lower()
        if proto not in ("udp", "tcp"):
            raise bad("protocol", "protocol must be udp or tcp")
        try:
            check_host(host, port)
        except EgressBlockedError as exc:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "audit_sink_destination_blocked", str(exc)) from exc
        return {"host": host, "port": port, "protocol": proto, "app_name": str(raw.get("app_name") or "mymlflow")[:48]}, None
    if kind == "http":
        url = str(raw.get("url") or "").strip()
        if not url.startswith(("https://", "http://")):
            raise bad("url", "url must be an http(s) URL")
        require_public_destination(url)
        style = str(raw.get("style") or "json")
        if style not in HTTP_STYLES:
            raise bad("style", "style must be json or splunk_hec")
        token = str(secret or "").strip() or None
        return {"url": url, "style": style}, token
    if kind == "s3":
        bucket = str(raw.get("bucket") or "").strip()
        if not bucket:
            raise bad("bucket", "bucket is required")
        mode = str(raw.get("lock_mode") or "COMPLIANCE").upper()
        if mode not in _LOCK_MODES:
            raise bad("lock_mode", "lock_mode must be COMPLIANCE or GOVERNANCE")
        days = int(raw.get("retention_days") or 365)
        if not 1 <= days <= 36500:
            raise bad("retention_days", "retention_days is not valid")
        endpoint = str(raw.get("endpoint_url") or "").strip() or None
        if endpoint:
            require_public_destination(endpoint)
        cfg = {
            "bucket": bucket,
            "prefix": str(raw.get("prefix") or "audit").strip("/"),
            "region": str(raw.get("region") or "").strip() or None,
            "endpoint_url": endpoint,
            "lock_mode": mode,
            "retention_days": days,
        }
        if not isinstance(secret, dict) or not secret.get("access_key_id") or not secret.get("secret_access_key"):
            raise bad("secret", "access_key_id and secret_access_key are required")
        return cfg, json.dumps({"access_key_id": secret["access_key_id"], "secret_access_key": secret["secret_access_key"]})
    raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "audit_sink_kind_unknown", "unknown audit stream kind", kind=kind)


def _secret(sink: AuditSink) -> Any:
    if not sink.secret_encrypted:
        return None
    raw = decrypt(sink.secret_encrypted)
    if sink.kind == "s3":
        return json.loads(raw)
    return raw


# ------------------------------------------------------------------ records


def record_of(row: AuditLog, email: str | None) -> dict[str, Any]:
    rec = audit_export._record(row, email)
    rec["chain_seq"] = row.chain_seq
    rec["prev_hash"] = row.prev_hash
    rec["entry_hash"] = row.entry_hash
    return rec


def _next_rows(db: Session, sink: AuditSink, limit: int, lag: int) -> list[AuditLog]:
    conds = [audit_export.workspace_scope(sink.workspace_id), AuditLog.created_at <= datetime.now(UTC) - timedelta(seconds=lag)]
    if sink.cursor_at is not None:
        at = sink.cursor_at
        conds.append(or_(AuditLog.created_at > at, and_(AuditLog.created_at == at, AuditLog.id > (sink.cursor_id or ""))))
    return list(
        db.scalars(select(AuditLog).where(*conds).order_by(AuditLog.created_at.asc(), AuditLog.id.asc()).limit(limit)).all()
    )


# ------------------------------------------------------------------ destinations


def _syslog_line(rec: dict[str, Any], app: str) -> bytes:
    stamp = rec.get("created_at") or datetime.now(UTC).isoformat()
    pri = 16 * 8 + 6  # local0.info
    msgid = str(rec.get("action") or "-").replace(" ", "_")[:32] or "-"
    host = socket.gethostname()[:255] or "-"
    body = json.dumps(rec, default=str, separators=(",", ":"))
    return f"<{pri}>1 {stamp} {host} {app} - {msgid} - {body}".encode()


def _send_syslog(cfg: dict[str, Any], records: list[dict[str, Any]]) -> None:
    from pycaret_server.security.egress import check_host

    check_host(cfg["host"], cfg["port"])
    lines = [_syslog_line(r, cfg.get("app_name", "mymlflow")) for r in records]
    try:
        if cfg["protocol"] == "udp":
            with socket.socket(socket.AF_INET6 if ":" in cfg["host"] else socket.AF_INET, socket.SOCK_DGRAM) as s:
                for line in lines:
                    s.sendto(line[:65000], (cfg["host"], cfg["port"]))
        else:
            with socket.create_connection((cfg["host"], cfg["port"]), timeout=10) as s:
                s.sendall(b"".join(line + b"\n" for line in lines))
    except OSError as exc:
        raise SinkError(f"syslog: {type(exc).__name__}: {str(exc)[:200]}") from exc


def _send_http(cfg: dict[str, Any], token: str | None, records: list[dict[str, Any]]) -> None:
    headers = {"Content-Type": "application/json"}
    if cfg.get("style") == "splunk_hec":
        if token:
            headers["Authorization"] = f"Splunk {token}"
        body = "".join(
            json.dumps({"time": _epoch(r.get("created_at")), "source": "mymlflow", "sourcetype": "mymlflow:audit", "event": r}, default=str)
            for r in records
        )
        content = body.encode()
    else:
        if token:
            headers["Authorization"] = f"Bearer {token}"
        content = json.dumps({"source": "mymlflow", "events": records}, default=str).encode()
    try:
        with net.client(timeout=15.0) as client:
            resp = client.post(cfg["url"], content=content, headers=headers)
    except Exception as exc:  # noqa: BLE001
        raise SinkError(f"http: {type(exc).__name__}: {str(exc)[:200]}") from exc
    if not resp.is_success:
        raise SinkError(f"http: HTTP {resp.status_code}")


def _epoch(stamp: Any) -> float:
    try:
        return datetime.fromisoformat(str(stamp)).timestamp()
    except ValueError:
        return datetime.now(UTC).timestamp()


def _s3_client(cfg: dict[str, Any], secret: dict[str, Any]) -> Any:
    if _s3_factory is not None:
        return _s3_factory(cfg, secret)
    try:
        import boto3  # type: ignore[import-not-found]
    except ImportError as exc:
        raise SinkError("boto3 is not installed on this server") from exc
    kw: dict[str, Any] = {
        "aws_access_key_id": secret["access_key_id"],
        "aws_secret_access_key": secret["secret_access_key"],
    }
    if cfg.get("region"):
        kw["region_name"] = cfg["region"]
    if cfg.get("endpoint_url"):
        kw["endpoint_url"] = cfg["endpoint_url"]
    return boto3.client("s3", **kw)


def s3_key(sink: AuditSink, records: list[dict[str, Any]]) -> str:
    first, last = records[0], records[-1]
    day = str(first.get("created_at") or "")[:10] or datetime.now(UTC).strftime("%Y-%m-%d")
    y, m, d = (day.split("-") + ["00", "00"])[:3]
    prefix = (sink.config or {}).get("prefix") or "audit"
    return f"{prefix}/{sink.workspace_id}/{y}/{m}/{d}/{first['id']}_{last['id']}.ndjson"


def _send_s3(sink: AuditSink, secret: dict[str, Any], records: list[dict[str, Any]]) -> None:
    cfg = sink.config
    client = _s3_client(cfg, secret)
    body = ("\n".join(json.dumps(r, default=str, separators=(",", ":")) for r in records) + "\n").encode()
    until = datetime.now(UTC) + timedelta(days=int(cfg["retention_days"]))
    try:
        client.put_object(
            Bucket=cfg["bucket"],
            Key=s3_key(sink, records),
            Body=body,
            ContentType="application/x-ndjson",
            ChecksumAlgorithm="SHA256",
            ObjectLockMode=cfg["lock_mode"],
            ObjectLockRetainUntilDate=until,
        )
    except SinkError:
        raise
    except Exception as exc:  # noqa: BLE001 - botocore errors carry a code we can show
        code = getattr(exc, "response", {}).get("Error", {}).get("Code") if hasattr(exc, "response") else None
        raise SinkError(f"s3: {code or type(exc).__name__}: {str(exc)[:200]}") from exc


def deliver(sink: AuditSink, records: list[dict[str, Any]]) -> None:
    if sink.kind == "syslog":
        _send_syslog(sink.config, records)
    elif sink.kind == "http":
        _send_http(sink.config, _secret(sink), records)
    elif sink.kind == "s3":
        _send_s3(sink, _secret(sink), records)
    else:
        raise SinkError("unknown kind")


# ------------------------------------------------------------------ shipping


def ship(db: Session, sink: AuditSink, *, max_batches: int = MAX_BATCHES_PER_TICK) -> dict[str, Any]:
    """Send what is new; stops at the first failure (the cursor stays, the next tick retries)."""
    from pycaret_server.config import get_settings

    s = get_settings()
    shipped = 0
    for _ in range(max_batches):
        rows = _next_rows(db, sink, s.audit_sink_batch, s.audit_sink_lag_seconds)
        if not rows:
            break
        ids = {r.user_id for r in rows if r.user_id}
        emails = dict(db.execute(select(User.id, User.email).where(User.id.in_(ids))).all()) if ids else {}
        records = [record_of(r, emails.get(r.user_id) if r.user_id else None) for r in rows]
        try:
            deliver(sink, records)
        except SinkError as exc:
            sink.last_ship_at = datetime.now(UTC)
            sink.last_status, sink.last_error = "error", str(exc)[:500]
            db.commit()
            return {"shipped": shipped, "status": "error", "error": sink.last_error}
        except Exception as exc:  # noqa: BLE001
            sink.last_ship_at = datetime.now(UTC)
            sink.last_status, sink.last_error = "error", f"{type(exc).__name__}: {str(exc)[:300]}"
            db.commit()
            return {"shipped": shipped, "status": "error", "error": sink.last_error}
        last = rows[-1]
        sink.cursor_at, sink.cursor_id = last.created_at, last.id
        sink.shipped_total = int(sink.shipped_total or 0) + len(rows)
        shipped += len(rows)
        sink.last_ship_at = datetime.now(UTC)
        sink.last_status, sink.last_error = "ok", None
        db.commit()
        if len(rows) < s.audit_sink_batch:
            break
    if shipped == 0 and sink.last_status is None:
        sink.last_status = "ok"
        db.commit()
    return {"shipped": shipped, "status": sink.last_status, "error": sink.last_error}


def check_delivery(sink: AuditSink) -> None:
    """Send one marker record (not an audit row) so the destination can be checked."""
    rec = {
        "id": "test",
        "created_at": datetime.now(UTC).isoformat(),
        "workspace_id": sink.workspace_id,
        "action": "audit.stream.test",
        "method": "EVENT",
        "path": "event/audit.stream.test",
        "payload": {"note": "connection test"},
    }
    deliver(sink, [rec])


def run_all() -> int:
    """One scheduler tick: ship every enabled sink. Returns the rows shipped."""
    from pycaret_server.db import session as _sess

    total = 0
    with _sess.session_factory() as db:
        for sink in db.scalars(select(AuditSink).where(AuditSink.enabled.is_(True))).all():
            try:
                total += ship(db, sink)["shipped"]
            except Exception:  # noqa: BLE001 - one sink never blocks the others
                _log.exception("audit sink %s failed", sink.id)
                db.rollback()
    return total
