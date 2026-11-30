"""Child process entry point: ``python -m pycaret_server.dataprep.build_main <data_source_id>``.

The parent kills this process at the build deadline, so a single huge pandas
call cannot run past it. The outcome (ready or failed with a code) is written
to the data source row; the exit code is non-zero only for a crash.
"""

from __future__ import annotations

import logging
import sys


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        return 2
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
