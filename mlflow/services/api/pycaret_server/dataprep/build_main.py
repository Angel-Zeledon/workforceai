"""Child process entry point: ``python -m pycaret_server.dataprep.build_main <data_source_id>``.

The parent kills this process at the build deadline, so a single huge pandas
call cannot run past it. The outcome (ready or failed with a code) is written
to the data source row; the exit code is non-zero only for a crash.
"""

from __future__ import annotations

import logging
import os
import sys


def apply_limits(env: dict[str, str] | None = None) -> None:
    """Cap this process (POSIX): address space, largest file written, CPU seconds.

    Values come from the parent through ``DATAPREP_CHILD_*`` variables; 0 or unset
    means no limit. Done here, not in a ``preexec_fn``, which is unsafe in a
    threaded parent.
    """
    env = os.environ if env is None else env
    try:
        import resource
    except ImportError:  # Windows
        return
    for var, kind, scale in (
        ("DATAPREP_CHILD_MEMORY_MB", resource.RLIMIT_AS, 1024 * 1024),
        ("DATAPREP_CHILD_FILE_MB", resource.RLIMIT_FSIZE, 1024 * 1024),
        ("DATAPREP_CHILD_CPU_SECONDS", resource.RLIMIT_CPU, 1),
    ):
        try:
            value = int(float(env.get(var, "0") or 0))
        except ValueError:
            continue
        if value > 0:
            resource.setrlimit(kind, (value * scale, value * scale))


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        return 2
    apply_limits()
    from pycaret_server.dataprep.service import compute_derived
    from pycaret_server.db import get_session

    session = get_session()
    try:
        compute_derived(session, argv[1], queue_deps=False)
    except Exception:  # noqa: BLE001 - the parent records the failure
        logging.getLogger("pycaret.dataprep").exception("derived dataset build crashed")
        return 1
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
