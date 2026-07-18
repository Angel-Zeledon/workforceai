"""Excel-upload datasource driver.

Reads an ``.xlsx``/``.xls`` workbook that the user uploaded via
``POST /workspaces/{id}/data-sources/upload-excel``. Mirrors
``csv_driver.py`` exactly except it goes through ``pandas.read_excel``
(needs the optional ``openpyxl`` — ``pycaret-server[excel]`` — to read
``.xlsx``) and exposes the workbook's sheet names via ``list_tables``.

``config['sheet_name']`` selects which sheet ``introspect``/``read_full``
read; it defaults to the first sheet (index ``0``), matching pandas'
own default. The ``secret_value`` arg is unused (uploads carry no
credentials), kept in the signature for protocol uniformity.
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


class ExcelUploadDriver(DatasourceDriver):
    kind = "excel_upload"

    def _read_bytes(self, config: dict[str, Any]) -> bytes:
        from pycaret_server.storage import get_object_store

        uri = config.get("path") or config.get("stored_path") or config.get("uri")
        if not uri:
            raise DatasourceDriverError(
                "excel_upload config missing 'path' / 'stored_path' / 'uri'"
            )
        store = get_object_store()
        return store.get_bytes(uri)

    def _sheet_name(self, config: dict[str, Any]) -> str | int:
        return config.get("sheet_name", 0)

    def test_connection(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> tuple[bool, str | None]:
        try:
            import pandas as pd

            blob = self._read_bytes(config)
            pd.read_excel(io.BytesIO(blob), sheet_name=self._sheet_name(config), nrows=1)
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> list[str]:
        """Return the workbook's sheet names (one workbook can hold many)."""
        import pandas as pd

        blob = self._read_bytes(config)
        with pd.ExcelFile(io.BytesIO(blob)) as xls:
            return [str(s) for s in xls.sheet_names]

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
        sample_rows: int = 20,
    ) -> SchemaDescription:
        import pandas as pd

        blob = self._read_bytes(config)
        df = pd.read_excel(io.BytesIO(blob), sheet_name=self._sheet_name(config))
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

        return pd.read_excel(
            io.BytesIO(self._read_bytes(config)), sheet_name=self._sheet_name(config)
        )
