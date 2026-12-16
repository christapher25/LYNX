"""N1 discovery on the circular feed: candidate index-change documents for a date range. Pure parsing here; the network call is in scripts/n1_discover.py."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from constituents.fetch import to_approved

FEED = "https://www.nseindia.in/api/circulars"
PATTERN = re.compile(r"constituent|reconstitut|index (change|revision)|changes? in (the )?(nifty|index)|nifty.*(includ|exclu|replac)", re.I)
MAX_DAYS_SHORT = 150          # beyond this a run is LEAD's (a run_job job), not a DEV probe


def feed_url(start: date, end: date) -> str:
    if end < start:
        raise ValueError("end before start")
    return f"{FEED}?fromDate={start:%d-%m-%Y}&toDate={end:%d-%m-%Y}"


def parse_feed(raw: bytes | str) -> list[dict]:
    """Candidate rows (date, department, subject, url, filename) whose subject looks like an index change. Raises on a feed without data."""
    obj = json.loads(raw)
    if not isinstance(obj, dict) or not isinstance(obj.get("data"), list):
        raise ValueError("circular feed without a data list")
    out = []
    for r in obj["data"]:
        sub = str(r.get("sub", ""))
        if PATTERN.search(sub):
            out.append({"date": datetime.strptime(str(r["cirDate"]), "%Y%m%d").date(), "department": r.get("circDepartment"),
                        "subject": sub, "url": to_approved(r["circFilelink"]), "filename": r.get("circFilename")})
    return sorted(out, key=lambda x: (x["date"], x["filename"] or ""))


def in_range(rows: list[dict], start: date, end: date) -> list[dict]:
    """The feed ignores unknown parameters silently, so the range is enforced on the rows too."""
    return [r for r in rows if start <= r["date"] <= end]
