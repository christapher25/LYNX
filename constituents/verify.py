"""Member-count verifier: on every session each index must hold exactly its official count. Reports failures; changes nothing."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from constituents.reconstruct import membership_by_session
from constituents.schema import INDEX_COLUMNS_REPORT, INDEX_COUNTS


def verify(base: pd.DataFrame, changes: pd.DataFrame, sessions, counts: dict | None = None) -> list[tuple]:
    """List of (index, date, count, expected) for every failing session of every index. Read-only on its inputs."""
    counts = counts or INDEX_COUNTS
    sessions = list(sessions)
    bad = []
    for index, expected in counts.items():
        for day, members in membership_by_session(index, base, changes, sessions).items():
            if len(members) != expected:
                bad.append((index, day, len(members), expected))
    return bad


def write_report(failures: list[tuple], path) -> Path:
    path = Path(path)
    pd.DataFrame(failures, columns=INDEX_COLUMNS_REPORT).to_csv(path, index=False)
    return path
