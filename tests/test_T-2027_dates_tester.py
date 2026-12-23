"""T-2027, VERIFIER minor 1: the 2027 holiday dates the owner committed in 4b3a84f are pinned. A change needs the owner's check and this list."""
import json
from pathlib import Path

import config

def test_the_2027_holidays_are_the_owners():
    raw = json.loads(Path(config.nse_holidays_path(2027)).read_text(encoding="utf-8"))
    assert sorted(x if isinstance(x, str) else x["date"] for x in raw["holidays"]) == ['2027-01-26', '2027-03-10', '2027-03-22', '2027-03-26', '2027-04-14', '2027-04-15', '2027-04-19', '2027-05-17', '2027-06-16', '2027-10-29']


def test_the_2027_special_sessions_are_the_owners():
    raw = json.loads(Path(config.nse_holidays_path(2027)).read_text(encoding="utf-8"))
    assert sorted(x if isinstance(x, str) else x["date"] for x in raw["special_sessions"]) == ['2027-10-29']
