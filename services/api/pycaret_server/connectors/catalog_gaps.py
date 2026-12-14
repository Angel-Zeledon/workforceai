"""Sources the owner asked for that this install cannot offer, and why.

Every entry is a *license* gap, never a missing feature: the only Python client for the
source is not MIT / BSD / Apache-2.0 / ISC / PSF, so it is not shipped. ``alternative`` names
what to use today.
"""

from __future__ import annotations

GAPS: tuple[dict[str, str], ...] = (
    {
        "kind": "sftp",
        "label": "SFTP",
        "group": "files",
        "reason": "no_permissive_client",
        "detail": (
            "The Python SFTP clients (paramiko, asyncssh, ssh2-python) are LGPL, EPL or GPL "
            "licensed."
        ),
        "alternative": "Copy the file to a bucket (S3 / GCS / Azure) or an HTTPS link, or upload it.",
    },
    {
        "kind": "db2",
        "label": "IBM Db2",
        "group": "databases",
        "reason": "no_permissive_client",
        "detail": (
            "ibm_db is Apache-2.0 but installs IBM's proprietary CLI driver; no fully "
            "permissive client exists."
        ),
        "alternative": "Use the generic ODBC connector with the IBM Db2 ODBC driver you installed.",
    },
)
