"""Parquet-upload datasource driver.

Reads a ``.parquet`` file that the user uploaded via
``POST /workspaces/{id}/data-sources/upload-parquet``. Mirrors
``csv_driver.py`` exactly except it goes through ``pandas.read_parquet``
(needs the optional ``pyarrow`` — ``pycaret-server[parquet]``). Like a
CSV upload, one file is one logical "table" — no sheet/table concept to
enumerate — so ``list_tables`` returns a single-item list.

The ``secret_value`` arg is unused (uploads carry no credentials), kept
in the signature for protocol uniformity.
"""

from __future__ import annotations

import io
from typing import Any

from pycaret_server.datasources._sql_common import jsonable
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)


class ParquetUploadDriver(DatasourceDriver):
    kind = "parquet_upload"

    def _read_bytes(self, config: dict[str, Any]) -> bytes:
        from pycaret_server.storage import get_object_store

        uri = config.get("path") or config.get("stored_path") or config.get("uri")
        if not uri:
            raise DatasourceDriverError(
                "parquet_upload config missing 'path' / 'stored_path' / 'uri'"
            )
        store = get_object_store()
        return store.get_bytes(uri)

    def test_connection(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> tuple[bool, str | None]:
        try:
            import pandas as pd

            blob = self._read_bytes(config)
            pd.read_parquet(io.BytesIO(blob))
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> list[str]:
        # A Parquet upload is one logical "table" — the file itself.
        return [str(config.get("name") or config.get("path") or "parquet")]

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
        sample_rows: int = 20,
    ) -> SchemaDescription:
        import pandas as pd

        blob = self._read_bytes(config)
        df = pd.read_parquet(io.BytesIO(blob))
        columns = []
        for col in df.columns:
            s = df[col]
            sample = s.dropna().iloc[0] if s.dropna().shape[0] else None
            columns.append(
                {
                    "name": str(col),
                    "dtype": str(s.dtype),
                    "nullable": bool(s.isna().any()),
                    "sample": jsonable(sample),
                }
            )
        sample_df = df.head(sample_rows).to_dict(orient="records")
        return SchemaDescription(
            columns=columns,
            row_count=int(len(df)),
            byte_count=len(blob),
            sample_rows=[{k: jsonable(v) for k, v in row.items()} for row in sample_df],
        )

    def read_full(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> Any:
        import pandas as pd

        return pd.read_parquet(io.BytesIO(self._read_bytes(config)))
