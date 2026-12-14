"""``parquet_dataset``: a data source that only exists as partitioned Parquet.

The output of an out-of-core recipe or of a partitioned batch prediction is
registered as a data source of this kind so it can be profiled, sampled for
training and scored again. Every existing reader that calls ``read_full`` gets
the whole table only when it fits the memory budget; past it the read is
refused with ``scale_would_exceed_memory`` (413) instead of an out-of-memory
crash, and the scale routes (profile, sample, partitioned batch) are the way in.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)

KIND = "parquet_dataset"


def _row(config: dict[str, Any]) -> Any:
    from pycaret_server.datasources.uploads import driver_workspace
    from pycaret_server.db import ScaleDataset, get_session

    ws = driver_workspace(config)
    sid = config.get("scale_dataset_id")
    if not isinstance(sid, str) or not sid:
        raise DatasourceDriverError("this large dataset has no stored data")
    session = get_session()
    try:
        row = session.get(ScaleDataset, sid)
        if row is None or row.workspace_id != ws or row.status != "ready":
            raise DatasourceDriverError("this large dataset is not ready or no longer exists")
        session.expunge(row)
        return row
    finally:
        session.close()


class ParquetDatasetDriver(DatasourceDriver):
    kind = KIND

    def test_connection(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> tuple[bool, str | None]:
        try:
            _row(config)
            return True, None
        except DatasourceDriverError as exc:
            return False, str(exc)

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        return ["dataset"]

    def introspect(
        self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20
    ) -> SchemaDescription:
        from pycaret_server.datasources._sql_common import (
            columns_from_dataframe,
            sample_rows_from_dataframe,
        )
        from pycaret_server.scale.store import PartitionedDataset, iter_frames

        row = _row(config)
        ds = PartitionedDataset.from_row(row)
        head = None
        for frame in iter_frames(ds, batch_rows=max(1, int(sample_rows))):
            head = frame.head(int(sample_rows))
            break
        if head is None:
            import pandas as pd

            head = pd.DataFrame(columns=ds.column_names)
        return SchemaDescription(
            columns=columns_from_dataframe(head, nullable=True),
            row_count=ds.rows,
            byte_count=ds.bytes,
            sample_rows=sample_rows_from_dataframe(head),
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        from pycaret_server.scale.errors import ScaleError
        from pycaret_server.scale.store import PartitionedDataset, read_frame

        ds = PartitionedDataset.from_row(_row(config))
        try:
            return read_frame(ds, what="this dataset")
        except ScaleError as exc:
            raise DatasourceDriverError(exc.message) from exc


def register() -> None:
    from pycaret_server.datasources import factory
    from pycaret_server.scale.spark import SparkDriver

    factory.register(KIND, ParquetDatasetDriver())
    factory.register("spark", SparkDriver())
