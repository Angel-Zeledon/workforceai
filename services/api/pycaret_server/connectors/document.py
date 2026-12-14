"""Base class of the document / key-value / wide-column connectors (NoSQL).

A NoSQL source has no fixed columns, so the contract of :class:`DatasourceDriver` is met
the way analysts expect it: a *collection* (or index, table, key pattern, container) becomes
one flattened table. Nested objects become ``a.b.c`` columns, lists stay as JSON text, and
the schema is **inferred from a sample** of documents (``sample_size``, default 200): fields
that never appear in the sample are not in the preview. The import reads every document up
to the row cap, so its columns are the union of what was read.

A subclass implements four small methods; limits, flattening, sampling, the plan's row cap,
the reader's own ``limit`` and the incremental key are handled here:

* :meth:`_connect`     -> a client (context manager is not required; ``_close`` runs always)
* :meth:`_ping`        -> raises when the connection does not work
* :meth:`_names`       -> collection / index / table names
* :meth:`_documents`   -> an iterator of ``dict`` documents, at most ``limit`` of them

Reads are read-only by construction: a subclass only ever calls read APIs.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from pycaret_server.connectors import common
from pycaret_server.datasources.base import ProbedConnection, SchemaDescription
from pycaret_server.datasources.sql_guard import InvalidNameError

DEFAULT_SAMPLE = 200
MAX_SAMPLE = 5_000


@dataclass(frozen=True)
class Increment:
    """Rows with ``key`` greater than ``after`` (server-computed from the last version)."""

    key: str
    after: Any

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> Increment | None:
        raw = config.get(common.INCREMENT_KEY)
        if isinstance(raw, Mapping) and raw.get("key") and raw.get("after") is not None:
            return cls(str(raw["key"]), raw["after"])
        return None


class DocumentDriver(ProbedConnection):
    """Template for collection-shaped sources. See the module docstring."""

    kind = "document"
    #: Config key naming the collection to read (``collection``, ``index``, ``table``...).
    target_key = "collection"

    # ------------------------------------------------------------ to implement

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        raise NotImplementedError

    def _close(self, client: Any) -> None:  # noqa: B027 - optional
        close = getattr(client, "close", None)
        if callable(close):
            close()

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        raise NotImplementedError

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        raise NotImplementedError

    def _documents(
        self,
        client: Any,
        config: dict[str, Any],
        *,
        target: str,
        limit: int,
        increment: Increment | None,
    ) -> Iterator[Mapping[str, Any]]:
        raise NotImplementedError

    def _estimate(self, client: Any, config: dict[str, Any], target: str) -> int | None:
        """Cheap row count, ``None`` when the store cannot give one without a scan."""
        return None

    # ----------------------------------------------------------------- helpers

    def _target(self, config: dict[str, Any]) -> str:
        t = config.get(self.target_key) or config.get("table") or config.get("collection")
        if not t or not str(t).strip():
            raise InvalidNameError(f"Choose a {self.target_key} to read.")
        return str(t).strip()

    def _open(self, config: dict[str, Any], secret: str | None) -> Any:
        return self._connect(dict(config), secret)

    @staticmethod
    def _sample_size(config: Mapping[str, Any], sample_rows: int) -> int:
        raw = config.get("sample_size")
        try:
            n = int(raw) if raw not in (None, "") else DEFAULT_SAMPLE
        except (TypeError, ValueError):
            n = DEFAULT_SAMPLE
        return max(int(sample_rows), min(max(n, 1), MAX_SAMPLE))

    # --------------------------------------------------------------- protocol

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        client = self._open(config, secret_value)
        try:
            self._ping(client, config)
        finally:
            self._close(client)

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        client = self._open(config, secret_value)
        try:
            return sorted(str(n) for n in self._names(client, config))
        finally:
            self._close(client)

    def describe_table(
        self, *, config: dict[str, Any], secret_value: str | None, table: str
    ) -> list[dict[str, Any]]:
        """Inferred columns of one collection (sample-based)."""
        cfg = {**config, self.target_key: table}
        return self.introspect(config=cfg, secret_value=secret_value, sample_rows=5).columns

    def introspect(
        self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20
    ) -> SchemaDescription:
        target = self._target(config)
        n = self._sample_size(config, sample_rows)
        cap = common.row_cap(config)
        user = common.user_limit(config)
        n = min(n, user) if user else n
        client = self._open(config, secret_value)
        try:
            docs = list(
                self._documents(
                    client, config, target=target, limit=min(n, cap), increment=None
                )
            )
            total = self._estimate(client, config, target)
        finally:
            self._close(client)
        df = common.frame_from_docs(docs)
        head = df.head(int(sample_rows))
        from pycaret_server.datasources._sql_common import sample_rows_from_dataframe

        return SchemaDescription(
            columns=common.infer_columns(df),
            row_count=total if total is not None else (len(df) if len(docs) < n else None),
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(head),
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        target = self._target(config)
        cap = common.row_cap(config)
        user = common.user_limit(config)
        want = min(user, cap) if user else cap
        client = self._open(config, secret_value)
        try:
            docs = list(
                self._documents(
                    client,
                    config,
                    target=target,
                    limit=want + 1,
                    increment=Increment.from_config(config),
                )
            )
        finally:
            self._close(client)
        if user is None:
            common.check_cap(len(docs), cap)
        elif len(docs) > want:
            docs = docs[:want]
        return common.frame_from_docs(docs)
