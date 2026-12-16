"""P-EXPORT CLI: write the signed v2 snapshot for one decided week of the forward log. loguru only.

    python scripts/export_snapshot.py --decision-date 2027-01-08 [--arm a] [--run 0] [--log-dir DIR] [--out PATH]

Paths and the key come from config (.env): SNAPSHOT_SIGNING_KEY_FILE, SNAPSHOT_KEY_ID, SIGNAL_SNAPSHOT_PATH. The forward log is only read.
Exit 0 written, 2 refused (nothing written)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from loguru import logger  # noqa: E402

from vanta import snapshot_export as ex  # noqa: E402


def main(argv=None, log=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--decision-date", required=True)
    ap.add_argument("--arm", default="a")
    ap.add_argument("--run", type=int, default=0)
    ap.add_argument("--log-dir", default=None, help="forward log folder (default config.FORWARD_LOG_DIR); read only")
    ap.add_argument("--out", default=None, help="default config.SIGNAL_SNAPSHOT_PATH")
    args = ap.parse_args(argv)
    try:
        key = ex.load_signing_key(config.SNAPSHOT_SIGNING_KEY_FILE)
        key_id = config.SNAPSHOT_KEY_ID
        if key_id is None:
            raise ex.ExportRefused("SNAPSHOT_KEY_ID is not set")
        if log is None:
            from vanta.forward_log import ForwardLog
            log = ForwardLog(Path(args.log_dir) if args.log_dir else config.FORWARD_LOG_DIR)
        ex.export_snapshot(log, args.decision_date, Path(args.out) if args.out else config.SIGNAL_SNAPSHOT_PATH, key, key_id, arm=args.arm, run=args.run)
    except (ex.ExportRefused, RuntimeError, ValueError) as e:
        logger.error("export refused, nothing written: {}", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
