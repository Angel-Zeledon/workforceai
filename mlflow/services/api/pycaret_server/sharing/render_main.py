"""Child process entry point: ``python -m pycaret_server.sharing.render_main <share_id>``."""

from __future__ import annotations

import logging
import sys


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        return 2
    from pycaret_server.sharing.charts import render_share

    try:
        render_share(argv[1])
    except Exception:  # noqa: BLE001 - the parent marks the share failed
        logging.getLogger("pycaret.share").exception("share render failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
