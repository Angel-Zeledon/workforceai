"""Start the server under test with a throwaway SQLite database (run inside the test image)."""

from __future__ import annotations

import os
import sys

DEFAULTS = {
    "PYCARET_DATABASE_URL": "sqlite:////tmp/conf.db",
    "PYCARET_JWT_SECRET": "conformance-only-secret",
    "PYCARET_ARTIFACT_DIR": "/tmp/conf-artifacts",
    "PYCARET_RATE_LIMIT_API_KEY": "0",
    "PYCARET_RATE_LIMIT_TRACKING_WRITES": "0",
    "PYCARET_RATE_LIMIT_TRACKING_RUNS": "0",
    "PYCARET_RATE_LIMIT_DEMO_IP": "0",
}
for k, v in DEFAULTS.items():
    os.environ.setdefault(k, v)

import uvicorn  # noqa: E402
from pycaret_server.app import create_app  # noqa: E402
from pycaret_server.db import Base, session  # noqa: E402

Base.metadata.create_all(session.engine)
uvicorn.run(create_app(), host="0.0.0.0", port=int(sys.argv[1]) if len(sys.argv) > 1 else 8020, log_level="info")
