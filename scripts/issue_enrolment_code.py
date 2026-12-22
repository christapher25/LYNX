"""P-ENROL: the operator's way to give an account its first passkey.

    python -m scripts.issue_enrolment_code --user <user id>

Prints the code once, to the terminal, and nothing else; it is not logged and cannot be shown again. A new code replaces the old one. The table is created by
`python -m api.privacy.userstore create-tables --url-from-config`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.privacy import enrolment, userstore


def main(argv=None, *, engine=None) -> int:
    ap = argparse.ArgumentParser(description="Issue a single-use enrolment code for one user.")
    ap.add_argument("--user", required=True, help="the user id")
    args = ap.parse_args(argv)
    try:
        code = enrolment.issue_code(engine if engine is not None else userstore.make_engine(), args.user)
    except enrolment.EnrolmentRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except (RuntimeError, userstore.DatabaseUnavailable) as exc:          # config's own errors name the variable only
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(code)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
