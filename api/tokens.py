"""Make a new API token. Prints the token ONCE and the line to add to the token-hash file; writes nothing.

    python -m api.tokens new --tier pro
"""
from __future__ import annotations

import argparse
import sys

from api.auth import TIERS, hash_token, new_token


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Print a new API token and its hash line (nothing is written).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("--tier", required=True, choices=list(TIERS))
    a = ap.parse_args(argv)
    token = new_token()
    print(f"token (shown once, give it to the user; it is not stored): {token}")
    print(f'hash line for the token-hash file: "{hash_token(token)}": "{a.tier}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
