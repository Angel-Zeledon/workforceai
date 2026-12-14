"""Save a DataFrame as a new CSV data source (training sets, clean copies of validated data).

One place applies the evaluation caps (dataset count, rows and columns, size) so every
feature that produces a table behaves the same.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.db import DataSource


def save_frame_as_source(
    db: Session,
    *,
    user_id: str,
    workspace_id: str,
    name: str,
    frame: Any,
    description: str,
    source_format: str,
) -> DataSource:
    """A new ``csv_upload`` data source holding ``frame`` (flushed, not committed)."""
    from pycaret_server.billing.account_limits import check_dataset_shape
    from pycaret_server.billing.plans import check_dataset_count, check_dataset_upload
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.images.features import _free_name
    from pycaret_server.storage import get_object_store

    check_dataset_count(db, workspace_id)
    check_dataset_shape(db, workspace_id, rows=len(frame), columns=len(frame.columns))
    buf = io.StringIO()
    frame.to_csv(buf, index=False)
    blob = buf.getvalue().encode("utf-8")
    check_dataset_upload(db, workspace_id, len(blob))
    uri = get_object_store().put_bytes(upload_key(workspace_id, str(uuid.uuid4()), ".csv"), blob)
    ds = DataSource(
        workspace_id=workspace_id,
        name=_free_name(db, workspace_id, name),
        kind="csv_upload",
        description=description,
        config={
            "path": uri,
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size_bytes": len(blob),
            "rows": int(len(frame)),
            "columns": [str(c) for c in frame.columns],
            "source_format": source_format,
            "uploaded_at": datetime.now(UTC).isoformat(),
        },
        created_by=user_id,
    )
    db.add(ds)
    db.flush()
    return ds
