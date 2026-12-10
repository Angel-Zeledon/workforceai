"""Where the SDK finds credentials when none are passed or set in the environment.

``~/.config/mymlflow/credentials.json`` (``{"api_key", "url", "workspace_id"}``) is written by
``mymlflow login`` on a laptop, and by the platform inside a notebook server (renewed before the
short-lived key expires), so ``Client()`` just works in both places. Environment variables win.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

ENV_CREDENTIALS_FILE = "MLFLOW_ES_CREDENTIALS_FILE"


def credentials_path() -> Path:
    override = os.environ.get(ENV_CREDENTIALS_FILE)
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "mymlflow" / "credentials.json"


def read_credentials(path: Path | None = None) -> dict[str, Any]:
    """The stored credentials, or ``{}`` when the file is missing or unreadable."""
    try:
        data = json.loads((path or credentials_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str) and v}


def write_credentials(data: dict[str, Any], path: Path | None = None) -> Path:
    """Write atomically with owner-only permissions (directory 0700, file 0600)."""
    target = path or credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".cred-", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def delete_credentials(path: Path | None = None) -> bool:
    try:
        (path or credentials_path()).unlink()
        return True
    except OSError:
        return False
