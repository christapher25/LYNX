"""Schema and official counts for the seven N1 indices."""
from __future__ import annotations

INDEX_COUNTS = {
    "Nifty 50": 50, "Nifty Next 50": 50, "Nifty 100": 100, "Nifty 200": 200, "Nifty 500": 500,
    "Nifty Midcap 150": 150, "Nifty Smallcap 250": 250,
}
CHANGE_COLUMNS = ["index", "symbol", "isin", "effective_date", "action", "source_url", "quote", "announced_at"]
# Notice bookkeeping (owner ruling 2026-12-16 on superseding): optional for hand-made tables, always written by scripts/n1_build.py.
NOTICE_COLUMNS = ["notice_id", "supersedes", "superseded_by", "conflict"]
BASE_COLUMNS = ["index", "as_of", "symbol", "isin", "source_url", "quote"]
ACTIONS = ("add", "remove")
INDEX_COLUMNS_REPORT = ["index", "date", "count", "expected"]
