"""Stream connectors: where prediction requests are read from and answers written to.

A source is three calls (so new brokers are small additions)::

    read(max_count, block_ms) -> list[Message]   # next messages for this consumer group
    ack(messages)                                # processed: never delivered again
    write(items)                                 # answers to the output stream / topic

- :class:`MemorySource`: in-process lists (tests, demos).
- :class:`RedisStreamSource`: Redis Streams with a consumer group (XREADGROUP / XACK /
  XADD). On start it first re-reads its own pending (read, never acked) entries, so a
  crash between scoring and ack re-delivers instead of losing (at-least-once).
- :class:`KafkaSource`: Kafka through ``confluent-kafka`` (Apache-2.0, optional extra
  ``kafka``), manual offset commits after the answers are written.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Protocol

_log = logging.getLogger("pycaret.serving_ops.streams")


@dataclass
class Message:
    id: str
    value: Any  # bytes | str | dict (Redis field map)
    key: str | None = None
    raw: Any = field(default=None, repr=False)


class StreamSource(Protocol):
    def read(self, max_count: int, block_ms: int) -> list[Message]: ...

    def ack(self, messages: list[Message]) -> None: ...

    def write(self, items: list[tuple[str | None, bytes]]) -> None: ...

    def close(self) -> None: ...


class SourceUnavailable(Exception):
    """The broker library is missing or the broker cannot be reached."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------- memory


class MemorySource:
    """Thread-safe in-memory stream (tests)."""

    def __init__(self, messages: list[Any] | None = None) -> None:
        self._lock = threading.Lock()
        self._pending: list[Message] = []
        self._next = 0
        self.acked: list[str] = []
        self.output: list[tuple[str | None, bytes]] = []
        self.closed = False
        for m in messages or []:
            self.push(m)

    def push(self, value: Any, key: str | None = None) -> str:
        with self._lock:
            self._next += 1
            mid = f"{self._next}-0"
            self._pending.append(Message(mid, value, key))
            return mid

    def read(self, max_count: int, block_ms: int) -> list[Message]:  # noqa: ARG002
        with self._lock:
            unacked = [m for m in self._pending if m.id not in self.acked]
            return unacked[:max_count]

    def ack(self, messages: list[Message]) -> None:
        with self._lock:
            self.acked.extend(m.id for m in messages)

    def write(self, items: list[tuple[str | None, bytes]]) -> None:
        with self._lock:
            self.output.extend(items)

    def close(self) -> None:
        self.closed = True


# --------------------------------------------------------------------- redis


class RedisStreamSource:
    """Redis Streams consumer group."""

    def __init__(
        self,
        client: Any,
        *,
        input_stream: str,
        output_stream: str | None,
        group: str,
        consumer: str,
        start: str = "latest",
        max_len: int = 100_000,
    ) -> None:
        self.client = client
        self.input = input_stream
        self.output = output_stream
        self.group = group
        self.consumer = consumer
        self.max_len = max_len
        self._backlog = True  # read our own pending entries first
        try:
            client.xgroup_create(
                input_stream, group, id="0" if start == "earliest" else "$", mkstream=True
            )
        except Exception as exc:  # noqa: BLE001 - BUSYGROUP = the group exists already
            if "BUSYGROUP" not in str(exc):
                raise SourceUnavailable("stream_connection_failed", str(exc)[:300]) from exc

    def read(self, max_count: int, block_ms: int) -> list[Message]:
        if self._backlog:
            got = self.client.xreadgroup(
                self.group, self.consumer, {self.input: "0"}, count=max_count
            )
            msgs = self._parse(got)
            if msgs:
                return msgs
            self._backlog = False
        got = self.client.xreadgroup(
            self.group, self.consumer, {self.input: ">"}, count=max_count, block=block_ms
        )
        return self._parse(got)

    @staticmethod
    def _parse(got: Any) -> list[Message]:
        out: list[Message] = []
        for _stream, entries in got or []:
            for mid, fields in entries or []:
                mid_s = mid.decode() if isinstance(mid, bytes) else str(mid)
                decoded = {
                    (k.decode() if isinstance(k, bytes) else str(k)): (
                        v.decode() if isinstance(v, bytes) else v
                    )
                    for k, v in (fields or {}).items()
                }
                value: Any = decoded.get("value", decoded.get("data", decoded))
                out.append(Message(mid_s, value, decoded.get("key")))
        return out

    def ack(self, messages: list[Message]) -> None:
        if messages:
            self.client.xack(self.input, self.group, *[m.id for m in messages])

    def write(self, items: list[tuple[str | None, bytes]]) -> None:
        if not self.output:
            return
        pipe = self.client.pipeline()
        for key, value in items:
            fields = {"value": value}
            if key:
                fields["key"] = key
            pipe.xadd(self.output, fields, maxlen=self.max_len, approximate=True)
        pipe.execute()

    def close(self) -> None:
        try:
            self.client.close()
        except Exception:  # noqa: BLE001
            pass


def redis_client(url: str) -> Any:
    try:
        import redis
    except ImportError as exc:
        raise SourceUnavailable(
            "stream_backend_unavailable",
            "Redis Streams need the redis package (server extra 'redis')",
        ) from exc
    return redis.Redis.from_url(url, socket_timeout=10, socket_connect_timeout=5)


# --------------------------------------------------------------------- kafka


def kafka_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("confluent_kafka") is not None


class KafkaSource:
    """Kafka consumer group with manual commits (``confluent-kafka``)."""

    def __init__(
        self,
        *,
        bootstrap: str,
        input_topic: str,
        output_topic: str | None,
        group: str,
        start: str = "latest",
        security_protocol: str | None = None,
        username: str | None = None,
        password: str | None = None,
        consumer: Any = None,
        producer: Any = None,
    ) -> None:
        self.input = input_topic
        self.output = output_topic
        if consumer is None or (output_topic and producer is None):
            try:
                import confluent_kafka
            except ImportError as exc:
                raise SourceUnavailable(
                    "stream_backend_unavailable",
                    "Kafka needs the confluent-kafka package (server extra 'kafka')",
                ) from exc
            base: dict[str, Any] = {"bootstrap.servers": bootstrap}
            if security_protocol:
                base["security.protocol"] = security_protocol
            if username:
                base["sasl.mechanism"] = "PLAIN"
                base["sasl.username"] = username
                base["sasl.password"] = password or ""
            if consumer is None:
                consumer = confluent_kafka.Consumer(
                    {
                        **base,
                        "group.id": group,
                        "enable.auto.commit": False,
                        "auto.offset.reset": "earliest" if start == "earliest" else "latest",
                    }
                )
            if output_topic and producer is None:
                producer = confluent_kafka.Producer(base)
        self.consumer = consumer
        self.producer = producer
        self.consumer.subscribe([input_topic])

    def read(self, max_count: int, block_ms: int) -> list[Message]:
        msgs = self.consumer.consume(num_messages=max_count, timeout=max(0.0, block_ms / 1000))
        out: list[Message] = []
        for m in msgs or []:
            if m.error() is not None:
                _log.info("kafka: %s", m.error())
                continue
            key = m.key()
            out.append(
                Message(
                    f"{m.partition()}:{m.offset()}",
                    m.value(),
                    key.decode() if isinstance(key, bytes) else key,
                    raw=m,
                )
            )
        return out

    def ack(self, messages: list[Message]) -> None:
        if not messages:
            return
        from confluent_kafka import TopicPartition

        latest: dict[tuple[str, int], int] = {}
        for m in messages:
            raw = m.raw
            k = (raw.topic(), raw.partition())
            latest[k] = max(latest.get(k, -1), raw.offset())
        self.consumer.commit(
            offsets=[TopicPartition(t, p, off + 1) for (t, p), off in latest.items()],
            asynchronous=False,
        )

    def write(self, items: list[tuple[str | None, bytes]]) -> None:
        if not self.output or self.producer is None:
            return
        for key, value in items:
            self.producer.produce(self.output, value=value, key=key)
        self.producer.flush(10)

    def close(self) -> None:
        try:
            self.consumer.close()
        except Exception:  # noqa: BLE001
            pass
