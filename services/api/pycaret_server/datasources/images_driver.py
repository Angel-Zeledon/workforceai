"""Driver of the ``images`` kind: the manifest of an image source as a table.

Training never reads an image source directly (it trains on the prepared
feature table, an ordinary CSV source). This driver exists so every generic
screen that asks a source for its schema or a sample (profile, lineage,
refresh) works for images too: one row per image with its class.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources.base import DatasourceDriver, SchemaDescription

IMAGE_SOURCE_KEY = "_image_source_id"
_COLUMNS = ("label", "name", "sha256", "width", "height")


def _frame(config: dict[str, Any]) -> Any:
    import pandas as pd

    from pycaret_server.images import store

    ws = config.get("_upload_workspace_id")
    sid = config.get(IMAGE_SOURCE_KEY)
    if not ws or not sid:
        raise ValueError("image source read without its workspace")
    manifest = store.read_manifest(config, str(ws), str(sid))
    return pd.DataFrame(
        [
            {
                "label": i["label"],
                "name": i["name"],
                "sha256": i["sha256"],
                "width": i["w"],
                "height": i["h"],
            }
            for i in manifest["images"]
        ],
        columns=list(_COLUMNS),
    )


class ImagesDriver(DatasourceDriver):
    kind = "images"

    def test_connection(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> tuple[bool, str | None]:
        try:
            _frame(config)
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> list[str]:
        return ["images"]

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
        sample_rows: int = 20,
    ) -> SchemaDescription:
        df = _frame(config)
        columns = [
            {
                "name": c,
                "dtype": str(df[c].dtype),
                "nullable": False,
                "sample": (
                    df[c].iloc[0].item() if hasattr(df[c].iloc[0], "item") else df[c].iloc[0]
                )
                if len(df)
                else None,
            }
            for c in df.columns
        ]
        return SchemaDescription(
            columns=columns,
            row_count=int(len(df)),
            byte_count=int(config.get("size_bytes") or 0) or None,
            sample_rows=df.head(sample_rows).to_dict(orient="records"),
        )

    def read_full(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> Any:
        return _frame(config)
